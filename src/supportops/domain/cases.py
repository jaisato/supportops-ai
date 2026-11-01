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

# Hours granted to an open case by priority. ``due_at`` persisted by an assignment wins over
# ``created_at`` plus this window, but the ``at_risk`` threshold always derives from the window.
SLA_HOURS_BY_PRIORITY: dict[str, int] = {"low": 72, "normal": 24, "high": 4}
SLA_DEFAULT_PRIORITY = "normal"
# Fraction of the priority window that marks the final stretch: 1 h, 6 h or 18 h left.
SLA_AT_RISK_FRACTION = 0.25
# Statuses whose clock has stopped. Every other status keeps counting, including
# ``waiting_customer``, ``escalated`` and ``failed``.
TERMINAL_STATUSES = {Status.RESOLVED, Status.CONFIRMED, Status.REJECTED}


def sla_window_hours(priority: str) -> int:
    """Hours granted by ``priority``; unknown values get the ``normal`` window."""
    return SLA_HOURS_BY_PRIORITY.get(priority, SLA_HOURS_BY_PRIORITY[SLA_DEFAULT_PRIORITY])


def sla_at_risk_seconds(priority: str) -> int:
    """Remaining seconds at or below which an open case is ``at_risk``.

    The threshold is 25 % of the *priority window* (3600 s for ``high``, 21600 s for
    ``normal``, 64800 s for ``low``), never a fraction of ``deadline - created_at``: a case
    whose ``due_at`` was moved by an assignment keeps the threshold of its priority.
    """
    return int(sla_window_hours(priority) * 3600 * SLA_AT_RISK_FRACTION)


def sla_evaluation(ticket: Ticket, now: datetime | None = None) -> dict[str, object]:
    """Classify a case against its SLA and expose the figures shown by the triage queue.

    The SQL aggregates behind ``GET /api/tickets/sla`` mirror these rules exactly:

    * ``deadline`` is ``due_at`` when an assignment persisted one, otherwise ``created_at``
      plus the priority window (``high`` 4 h, ``normal`` 24 h, ``low`` 72 h).
    * ``remaining_seconds`` is ``deadline - now`` truncated toward zero, so a deadline
      missed by less than one second still reads ``0``.
    * ``completed``: the status is terminal (``resolved``, ``confirmed`` or ``rejected``),
      whatever the deadline. The clock keeps running in every other status, including
      ``waiting_customer``, ``escalated`` and ``failed``: a case parked with the customer
      or with engineering can still breach.
    * ``breached``: ``remaining_seconds`` is negative. ``0`` is ``at_risk``, not ``breached``.
    * ``at_risk``: ``0 <= remaining_seconds <= sla_at_risk_seconds(priority)``; the boundary
      is inclusive, so exactly one hour left on a ``high`` case is already ``at_risk``.
    * ``ok``: anything else.
    """
    current_time = now or utcnow()
    deadline = ticket.due_at or (
        ticket.created_at + timedelta(hours=sla_window_hours(ticket.priority))
    )
    remaining_seconds = int((deadline - current_time).total_seconds())

    if ticket.status in TERMINAL_STATUSES:
        sla_status = "completed"
    elif remaining_seconds < 0:
        sla_status = "breached"
    elif remaining_seconds <= sla_at_risk_seconds(ticket.priority):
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
    ticket.due_at = utcnow() + timedelta(hours=sla_window_hours(priority))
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
