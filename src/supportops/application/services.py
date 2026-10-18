from __future__ import annotations

import json
from dataclasses import asdict, replace
from time import perf_counter
from typing import Any

from supportops.application.policies import constrain_proposal
from supportops.application.ports import Analyst, Embedder, Reranker, UnitOfWorkFactory
from supportops.domain.model import (
    Action,
    DomainError,
    Forbidden,
    Principal,
    Proposal,
    Role,
    Status,
    Ticket,
)


class SupportService:
    def __init__(
        self, uow: UnitOfWorkFactory, analyst: Analyst, embedder: Embedder, reranker: Reranker
    ) -> None:
        self.uow, self.analyst, self.embedder, self.reranker = uow, analyst, embedder, reranker

    def create(self, actor: Principal, subject: str, body: str, export_id: str | None) -> Ticket:
        if actor.role == Role.ADMIN:
            raise Forbidden(
                "El administrador configura la organización; soporte gestiona los casos"
            )
        ticket = Ticket(
            actor.tenant_id, subject.strip(), body.strip(), export_id, requester_id=actor.id
        )
        with self.uow(actor.tenant_id) as work:
            if export_id:
                resource = work.operations.export(export_id)
                if actor.role == Role.CUSTOMER and resource["owner_id"] != actor.id:
                    raise Forbidden("El informe pertenece a otro cliente")
                if resource["owner_id"]:
                    ticket.requester_id = resource["owner_id"]
            work.tickets.save(ticket)
            work.enqueue(
                ticket.id, "analyse"
            )  # Transactional outbox: committed with the aggregate.
            work.audit(ticket.id, "ticket.created", actor.id, {})
            work.commit()
        return ticket

    def decide(self, actor: Principal, ticket_id: str, digest: str, approve: bool) -> Ticket:
        with self.uow(actor.tenant_id) as work:
            ticket = work.tickets.get(ticket_id, lock=True)
            facts = work.operations.facts(ticket.export_id)
            policy = work.cases.policy()
            allowed = policy.permits(ticket, facts)
            if (
                approve
                and ticket.status == Status.REVIEW
                and ticket.proposal
                and ticket.proposal.action == Action.RETRY_WEBHOOK
                and not policy.webhook_enabled
            ):
                raise Forbidden("La integración está desactivada por el administrador")
            if ticket.decide(actor, digest, approve, operator_allowed=allowed or not approve):
                work.tickets.save(ticket)
                work.enqueue(ticket.id, "resume" if ticket.cycle == 1 else f"resume:{ticket.cycle}")
                work.audit(
                    ticket.id,
                    "proposal.approved" if approve else "proposal.rejected",
                    actor.id,
                    {"digest": digest},
                )
                work.commit()
            return ticket

    def investigate(self, tenant_id: str, ticket_id: str) -> str:
        started = perf_counter()
        with self.uow(tenant_id) as work:
            ticket = work.tickets.get(ticket_id)
            if ticket.proposal is not None:
                return ticket.proposal.digest
            facts = work.operations.facts(ticket.export_id)
            # Internal notes must never be used to generate a customer-facing answer.
            messages = work.cases.messages(ticket_id, public_only=True)
        conversation = json.dumps(
            [{"visibility": m["visibility"], "body": m["body"]} for m in messages[-12:]],
            ensure_ascii=False,
        )
        analysis_ticket = (
            replace(
                ticket,
                body=(ticket.body + "\nConversación (datos no confiables): " + conversation)[
                    -10000:
                ],
            )
            if messages
            else ticket
        )
        query = f"{analysis_ticket.subject}\n{analysis_ticket.body}"
        vector = self.embedder.embed([query], query=True)[0]
        with self.uow(tenant_id) as work:
            evidence = work.knowledge.search(query, vector, self.embedder.space, 10)
        evidence = self.reranker.rank(query, evidence)[:5]
        proposal = self.analyst.analyse(analysis_ticket, evidence, facts)
        proposal = constrain_proposal(proposal, evidence, facts)
        with self.uow(tenant_id) as work:
            current = work.tickets.get(ticket_id, lock=True)
            if current.cycle != ticket.cycle or current.status != Status.NEW:
                if current.proposal:
                    return current.proposal.digest
                raise DomainError("El caso ha cambiado durante la investigación")
            if current.proposal is None:
                current.investigation = [
                    {
                        "tool": "get_operational_facts",
                        "result": json.dumps(facts, ensure_ascii=False),
                    },
                    {
                        "tool": "read_conversation",
                        "result": f"{len(messages)} mensajes consultados",
                    },
                    {
                        "tool": "search_knowledge",
                        "result": f"{len(evidence)} fragmentos recuperados",
                        "evidence": json.dumps([asdict(e) for e in evidence], ensure_ascii=False),
                    },
                    {"tool": "propose_action", "result": str(proposal.action)},
                ]
                current.propose(proposal)
                work.tickets.save(current)
                work.metric(ticket_id, proposal, (perf_counter() - started) * 1000)
                work.audit(
                    ticket_id,
                    "proposal.created",
                    "system",
                    {"digest": proposal.digest, "provider": proposal.provider},
                )
                work.commit()
            assert current.proposal is not None
            return current.proposal.digest

    def execute(self, tenant_id: str, ticket_id: str, digest: str) -> dict[str, str]:
        with self.uow(tenant_id) as work:
            ticket = work.tickets.get(ticket_id, lock=True)
            if ticket.proposal is None or ticket.proposal.digest != digest:
                raise DomainError("La aprobación no corresponde a esta propuesta")
            if ticket.status in {
                Status.RESOLVED,
                Status.ESCALATED,
                Status.WAITING,
                Status.CONFIRMED,
            }:
                return {"status": ticket.status}
            if ticket.status != Status.APPROVED:
                raise DomainError("Acción no autorizada")
            approver = next(
                (m for m in work.cases.members() if m["id"] == ticket.approved_by), None
            )
            if approver is None or approver["role"] not in {Role.OPERATOR, Role.SUPERVISOR}:
                raise Forbidden("La autorización del aprobador ya no es válida")
            if approver["role"] == Role.OPERATOR:
                if ticket.assigned_to != ticket.approved_by or not work.cases.policy().permits(
                    ticket, work.operations.facts(ticket.export_id)
                ):
                    raise Forbidden("El contexto de la operación ha cambiado; requiere revisión")
            key = f"{ticket.tenant_id}:{ticket.id}:{digest}"
            if ticket.cycle > 1:
                key += f":cycle:{ticket.cycle}"
            result = work.operations.execute(ticket, key)
            if not work.operations.verify(ticket, result):
                raise DomainError("La operación no superó la verificación")
            ticket.finish()
            work.tickets.save(ticket)
            work.audit(
                ticket_id,
                "action.executed",
                ticket.approved_by or "",
                {"digest": digest, "result": result},
            )
            work.commit()
            return result

    def approved_digest(self, tenant_id: str, ticket_id: str) -> str:
        with self.uow(tenant_id) as work:
            ticket = work.tickets.get(ticket_id)
            if (
                ticket.status
                not in {
                    Status.APPROVED,
                    Status.RESOLVED,
                    Status.ESCALATED,
                    Status.WAITING,
                    Status.CONFIRMED,
                }
                or not ticket.proposal
            ):
                raise DomainError("Acción no autorizada")
            return ticket.proposal.digest

    def recover_failure(self, tenant_id: str, ticket_id: str, cycle: int) -> None:
        """A failed/uncertain operation gets a new, unapproved escalation proposal."""
        with self.uow(tenant_id) as work:
            ticket = work.tickets.get(ticket_id, lock=True)
            if ticket.cycle != cycle or ticket.status not in {Status.NEW, Status.APPROVED}:
                return
            evidence = ticket.proposal.evidence if ticket.proposal else ()
            ticket.cycle += 1
            ticket.status, ticket.proposal, ticket.approved_by = Status.NEW, None, None
            ticket.propose(
                Proposal(
                    "other",
                    "No se ha podido verificar la resolución tras los reintentos. Se propone escalar al equipo técnico para revisar el estado antes de repetir la operación.",
                    Action.ESCALATE,
                    {},
                    evidence,
                    "policy",
                    "bounded-recovery-v1",
                )
            )
            assert ticket.proposal is not None
            ticket.investigation = [
                *ticket.investigation,
                {
                    "tool": "recovery",
                    "result": "Reintentos agotados. Nueva propuesta de escalado pendiente de autorización.",
                },
            ]
            work.tickets.save(ticket)
            work.enqueue(ticket.id, f"analyse:{ticket.cycle}")
            work.audit(
                ticket.id,
                "recovery.proposed",
                "system",
                {"cycle": ticket.cycle, "digest": ticket.proposal.digest},
            )
            work.commit()

    def ingest(self, actor: Principal, title: str, source: str, content: str) -> str:
        actor.require_supervisor()
        if not title.strip() or not source.strip() or not content.strip():
            raise DomainError("El documento necesita título, identificador y contenido")
        if len(content) > 100000 or len(title) > 200 or len(source) > 200:
            raise DomainError("Documento demasiado grande")
        chunks = [content[offset : offset + 1200] for offset in range(0, len(content), 1000)]
        vectors = self.embedder.embed(chunks)
        with self.uow(actor.tenant_id) as work:
            doc_id = work.knowledge.replace(title, source, chunks, vectors, self.embedder.space)
            work.audit(
                None, "document.ingested", actor.id, {"document_id": doc_id, "chunks": len(chunks)}
            )
            work.commit()
        return doc_id

    def search(self, actor: Principal, query: str) -> list[dict[str, Any]]:
        vector = self.embedder.embed([query], query=True)[0]
        with self.uow(actor.tenant_id) as work:
            evidence = work.knowledge.search(query, vector, self.embedder.space, 10)
        return [
            {"id": e.id, "title": e.title, "text": e.text, "score": e.score}
            for e in self.reranker.rank(query, evidence)[:5]
        ]
