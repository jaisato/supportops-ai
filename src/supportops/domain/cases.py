"""Case lifecycle and bounded operational permissions; no framework dependencies."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from supportops.domain.model import (
    Action,
    Conflict,
    DomainError,
    Forbidden,
    Principal,
    Role,
    Status,
    Ticket,
    utcnow,
)

SLA_HOURS_BY_PRIORITY: dict[str, int] = {"low": 72, "normal": 24, "high": 4}
TERMINAL_STATUSES = {Status.RESOLVED, Status.CONFIRMED, Status.REJECTED}


def sla_evaluation(ticket: Ticket, now: datetime | None = None) -> dict[str, object]:
    """Calculate SLA status, effective deadline, and remaining seconds for a ticket."""
    current_time = now or utcnow()
    window_hours = SLA_HOURS_BY_PRIORITY.get(ticket.priority, 24)
    window_seconds = window_hours * 3600
    deadline = ticket.due_at or (ticket.created_at + timedelta(hours=window_hours))
    remaining_seconds = int((deadline - current_time).total_seconds())

    if ticket.status in TERMINAL_STATUSES:
        sla_status = "completed"
    elif remaining_seconds < 0:
        sla_status = "breached"
    elif remaining_seconds <= int(window_seconds * 0.25):
        sla_status = "at_risk"
    else:
        sla_status = "ok"

    return {
        "ticket_id": ticket.id,
        "subject": ticket.subject,
        "status": ticket.status.value,
        "priority": ticket.priority,
        "team": ticket.team,
        "assigned_to": ticket.assigned_to,
        "deadline": deadline,
        "remaining_seconds": remaining_seconds,
        "sla_status": sla_status,
    }


@dataclass(frozen=True)
class ResolutionPolicy:
    max_export_rows: int = 1000
    operator_retries: int = 1
    webhook_enabled: bool = True

    def __post_init__(self) -> None:
        if not 1 <= self.max_export_rows <= 10000 or not 0 <= self.operator_retries <= 3:
            raise DomainError("Límites de operación fuera de rango")

    def permits(self, ticket: Ticket, facts: dict[str, str]) -> bool:
        if not ticket.proposal:
            return False
        action = ticket.proposal.action
        if action in {Action.REPLY, Action.ASK_CUSTOMER, Action.ESCALATE}:
            return True
        if action == Action.RETRY_EXPORT:
            return (
                facts.get("export_status") == "failed"
                and int(facts.get("export_rows", "0")) <= self.max_export_rows
                and int(facts.get("export_executions", "0")) < self.operator_retries
            )
        return (
            self.webhook_enabled
            and facts.get("export_status") == "completed"
            and facts.get("delivery_status") == "failed"
            and int(facts.get("delivery_attempts", "0")) < self.operator_retries
        )


def assign(ticket: Ticket, actor: Principal, assignee: str, team: str, priority: str) -> None:
    ticket.require_visible(actor)
    if actor.role != Role.SUPERVISOR:
        if (
            actor.role != Role.OPERATOR
            or assignee != actor.id
            or ticket.assigned_to not in {None, actor.id}
        ):
            raise Forbidden("Solo puedes asumir un caso libre o gestionar el que tienes asignado")
    if team not in {"support", "operations", "engineering"} or priority not in {
        "low",
        "normal",
        "high",
    }:
        raise DomainError("Equipo o prioridad inválidos")
    if ticket.status == Status.APPROVED:
        raise Conflict("Espera a que termine la acción en cola")
    ticket.assigned_to, ticket.team, ticket.priority = assignee, team, priority
    ticket.due_at = utcnow() + timedelta(hours={"low": 72, "normal": 24, "high": 4}[priority])
    ticket.revision += 1


def restart(ticket: Ticket, actor: Principal) -> None:
    ticket.require_visible(actor)
    if actor.role != Role.CUSTOMER:
        ticket.require_agent(actor)
    if ticket.status not in {
        Status.WAITING,
        Status.RESOLVED,
        Status.CONFIRMED,
        Status.ESCALATED,
        Status.REJECTED,
        Status.FAILED,
    }:
        raise Conflict("El caso todavía tiene una investigación o una acción pendiente")
    ticket.cycle += 1
    ticket.proposal, ticket.approved_by = None, None
    ticket.status = Status.NEW
    ticket.revision += 1
