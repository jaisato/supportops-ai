"""Customer conversation, team workflow and organizational policy use cases."""

from dataclasses import asdict, replace
from typing import Any

from supportops.application.ports import UnitOfWorkFactory
from supportops.domain.cases import ResolutionPolicy, assign, restart
from supportops.domain.model import (
    Action,
    Conflict,
    DomainError,
    Forbidden,
    Principal,
    Role,
    Status,
    Ticket,
)


class CaseService:
    def __init__(self, uow: UnitOfWorkFactory):
        self.uow = uow

    def detail(self, actor: Principal, ticket_id: str) -> dict[str, Any]:
        with self.uow(actor.tenant_id) as work:
            ticket = work.tickets.get(ticket_id)
            ticket.require_visible(actor)
            data = asdict(ticket)
            data["proposal_digest"] = ticket.proposal.digest if ticket.proposal else None
            public = actor.role == Role.CUSTOMER
            data["messages"] = work.cases.messages(ticket_id, public_only=public)
            data["results"] = work.cases.results(ticket_id)
            if public:
                for key in ("proposal", "proposal_digest", "investigation", "approved_by"):
                    data.pop(key, None)
                data["results"] = [r for r in data["results"] if r.get("artifact_sha256")]
            else:
                data["timeline"] = work.cases.timeline(ticket_id)
                facts = work.operations.facts(ticket.export_id)
                policy = work.cases.policy()
                allowed = policy.permits(ticket, facts)
                disabled = bool(
                    ticket.proposal
                    and ticket.proposal.action == Action.RETRY_WEBHOOK
                    and not policy.webhook_enabled
                )
                can_decide = actor.role == Role.SUPERVISOR or (
                    actor.role == Role.OPERATOR and ticket.assigned_to == actor.id and allowed
                )
                data["authorization"] = {
                    "can_decide": can_decide and not disabled,
                    "reason": "La integración está desactivada por el administrador"
                    if disabled
                    else "Operación permitida dentro de los límites"
                    if allowed
                    else "Requiere revisión del supervisor por sus límites o contexto",
                    "requires_supervisor": not allowed,
                }
            return data

    def assign(
        self, actor: Principal, ticket_id: str, assignee: str, team: str, priority: str
    ) -> Ticket:
        with self.uow(actor.tenant_id) as work:
            ticket = work.tickets.get(ticket_id, lock=True)
            members = {m["id"]: m for m in work.cases.members()}
            if assignee not in members or members[assignee]["role"] not in {
                Role.OPERATOR,
                Role.SUPERVISOR,
            }:
                raise DomainError("El responsable debe ser un agente de esta organización")
            assign(ticket, actor, assignee, team, priority)
            work.tickets.save(ticket)
            work.audit(
                ticket.id,
                "case.assigned",
                actor.id,
                {"assignee": assignee, "team": team, "priority": priority},
            )
            work.commit()
            return ticket

    def message(
        self, actor: Principal, ticket_id: str, body: str, visibility: str, key: str
    ) -> str:
        if not body.strip() or len(body) > 12000 or visibility not in {"public", "internal"}:
            raise DomainError("Mensaje inválido")
        with self.uow(actor.tenant_id) as work:
            ticket = work.tickets.get(ticket_id, lock=True)
            ticket.require_visible(actor)
            if actor.role == Role.CUSTOMER:
                if visibility != "public":
                    raise Forbidden("El cliente no puede escribir notas internas")
            else:
                ticket.require_agent(actor)
            message_id = work.cases.message(
                ticket_id,
                actor.id,
                body.strip(),
                visibility,
                f"{actor.tenant_id}:{ticket_id}:{actor.id}:{key}",
            )
            work.audit(
                ticket_id,
                "message.created",
                actor.id,
                {"message_id": message_id, "visibility": visibility},
            )
            work.commit()
            return message_id

    def revise(
        self, actor: Principal, ticket_id: str, digest: str, answer: str, action: Action
    ) -> Ticket:
        if not answer.strip():
            raise DomainError("La respuesta no puede estar vacía")
        with self.uow(actor.tenant_id) as work:
            ticket = work.tickets.get(ticket_id, lock=True)
            ticket.require_agent(actor)
            if (
                ticket.status != Status.REVIEW
                or not ticket.proposal
                or ticket.proposal.digest != digest
            ):
                raise Conflict("La propuesta ha cambiado; vuelve a revisarla")
            # A human may change response, ask for information, or escalate. Operational
            # resources remain bound to the case and cannot be replaced by model/user input.
            if action not in {
                ticket.proposal.action,
                Action.REPLY,
                Action.ASK_CUSTOMER,
                Action.ESCALATE,
            }:
                raise DomainError("No se puede introducir esta operación en la propuesta")
            arguments = ticket.proposal.arguments if action == ticket.proposal.action else {}
            ticket.proposal = replace(
                ticket.proposal, answer=answer.strip(), action=action, arguments=arguments
            )
            ticket.revision += 1
            work.tickets.save(ticket)
            work.audit(
                ticket_id,
                "proposal.edited",
                actor.id,
                {"previous_digest": digest, "digest": ticket.proposal.digest},
            )
            work.commit()
            return ticket

    def reopen(self, actor: Principal, ticket_id: str) -> Ticket:
        with self.uow(actor.tenant_id) as work:
            ticket = work.tickets.get(ticket_id, lock=True)
            restart(ticket, actor)
            work.tickets.save(ticket)
            work.enqueue(ticket.id, f"analyse:{ticket.cycle}")
            work.audit(ticket_id, "case.reopened", actor.id, {"cycle": ticket.cycle})
            work.commit()
            return ticket

    def confirm(self, actor: Principal, ticket_id: str) -> Ticket:
        with self.uow(actor.tenant_id) as work:
            ticket = work.tickets.get(ticket_id, lock=True)
            ticket.require_visible(actor)
            if actor.id != ticket.requester_id or actor.role != Role.CUSTOMER:
                raise Forbidden("La confirmación corresponde al cliente solicitante")
            if ticket.status != Status.RESOLVED:
                raise Conflict("El caso aún no está resuelto")
            ticket.status = Status.CONFIRMED
            ticket.revision += 1
            work.tickets.save(ticket)
            work.audit(ticket_id, "case.confirmed", actor.id, {})
            work.commit()
            return ticket

    def link_export(self, actor: Principal, ticket_id: str, export_id: str) -> None:
        with self.uow(actor.tenant_id) as work:
            ticket = work.tickets.get(ticket_id, lock=True)
            ticket.require_visible(actor)
            if actor.role != Role.CUSTOMER:
                ticket.require_agent(actor)
            if ticket.status != Status.WAITING:
                raise Conflict("Solo se puede completar el informe mientras se esperan datos")
            report = work.operations.export(export_id)
            if report["owner_id"] != ticket.requester_id:
                raise Forbidden("El informe no pertenece al cliente de este caso")
            ticket.export_id = export_id
            ticket.revision += 1
            work.tickets.save(ticket)
            work.audit(ticket_id, "case.report_linked", actor.id, {"export_id": export_id})
            work.commit()

    def exports(self, actor: Principal) -> list[dict[str, Any]]:
        with self.uow(actor.tenant_id) as work:
            return work.operations.exports(actor.id if actor.role == Role.CUSTOMER else None)

    def create_export(self, actor: Principal, title: str) -> str:
        if not title.strip() or len(title) > 200:
            raise DomainError("Título inválido")
        if actor.role != Role.CUSTOMER:
            raise Forbidden("El informe de ejemplo se solicita desde el portal del cliente")
        with self.uow(actor.tenant_id) as work:
            export_id = work.operations.create_export(actor.id, title.strip())
            work.audit(
                None, "export.requested", actor.id, {"export_id": export_id, "dataset": "synthetic"}
            )
            work.commit()
            return export_id

    def download(self, actor: Principal, export_id: str) -> tuple[str, str]:
        with self.uow(actor.tenant_id) as work:
            row = work.operations.export(export_id)
            if actor.role == Role.CUSTOMER and row["owner_id"] != actor.id:
                raise Forbidden("Informe de otro cliente")
            artifact = work.operations.artifact(export_id)
            work.audit(
                None,
                "artifact.downloaded",
                actor.id,
                {"export_id": export_id, "sha256": artifact[1]},
            )
            work.commit()
            return artifact

    def configure(self, actor: Principal, policy: ResolutionPolicy) -> None:
        actor.require_admin()
        with self.uow(actor.tenant_id) as work:
            work.cases.set_policy(policy)
            work.audit(None, "policy.updated", actor.id, asdict(policy))
            work.commit()

    def role(self, actor: Principal, user_id: str, role: Role) -> None:
        actor.require_admin()
        with self.uow(actor.tenant_id) as work:
            work.cases.set_role(user_id, str(role))
            work.audit(
                None, "member.role_changed", actor.id, {"user_id": user_id, "role": str(role)}
            )
            work.commit()
