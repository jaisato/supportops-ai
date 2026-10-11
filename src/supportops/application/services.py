from __future__ import annotations

from time import perf_counter
from typing import Any

from supportops.application.policies import constrain_proposal
from supportops.application.ports import Analyst, Embedder, Reranker, UnitOfWorkFactory
from supportops.domain.model import DomainError, Principal, Status, Ticket


class SupportService:
    def __init__(
        self, uow: UnitOfWorkFactory, analyst: Analyst, embedder: Embedder, reranker: Reranker
    ) -> None:
        self.uow, self.analyst, self.embedder, self.reranker = uow, analyst, embedder, reranker

    def create(self, actor: Principal, subject: str, body: str, export_id: str | None) -> Ticket:
        ticket = Ticket(actor.tenant_id, subject.strip(), body.strip(), export_id)
        with self.uow(actor.tenant_id) as work:
            if export_id:
                work.operations.facts(export_id)  # Validate ownership, before enqueueing.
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
            if ticket.decide(actor, digest, approve):
                work.tickets.save(ticket)
                work.enqueue(ticket.id, "resume")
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
        query = f"{ticket.subject}\n{ticket.body}"
        vector = self.embedder.embed([query], query=True)[0]
        with self.uow(tenant_id) as work:
            evidence = work.knowledge.search(query, vector, self.embedder.space, 10)
        evidence = self.reranker.rank(query, evidence)[:5]
        proposal = self.analyst.analyse(ticket, evidence, facts)
        proposal = constrain_proposal(proposal, evidence, facts)
        with self.uow(tenant_id) as work:
            current = work.tickets.get(ticket_id, lock=True)
            if current.proposal is None:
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
            if ticket.status in {Status.RESOLVED, Status.ESCALATED}:
                return {"status": ticket.status}
            if ticket.status != Status.APPROVED:
                raise DomainError("Acción no autorizada")
            key = f"{ticket.tenant_id}:{ticket.id}:{digest}"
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
