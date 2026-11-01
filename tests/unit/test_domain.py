from dataclasses import replace
from datetime import timedelta

import pytest

from supportops.domain.cases import sla_at_risk_seconds, sla_evaluation, sla_window_hours
from supportops.domain.model import (
    Action,
    Conflict,
    DomainError,
    Evidence,
    Forbidden,
    Principal,
    Proposal,
    Role,
    Status,
    Ticket,
    utcnow,
)


def proposal(**changes):
    return replace(
        Proposal(
            "plan",
            "Respuesta respaldada",
            Action.REPLY,
            {},
            (Evidence("doc", "Plan", "Pro"),),
            "demo",
            "v1",
        ),
        **changes,
    )


def supervisor(tenant="tenant"):
    return Principal("user", tenant, "supervisor@example.test", Role.SUPERVISOR)


@pytest.mark.parametrize(
    "subject,body",
    [
        ("", "text"),
        (" " * 4, "text"),
        ("a" * 201, "text"),
        ("subject", ""),
        ("subject", "a" * 10001),
    ],
)
def test_ticket_rejects_invalid_content(subject, body):
    with pytest.raises(DomainError):
        Ticket("tenant", subject, body)


@pytest.mark.parametrize(
    "changes",
    [
        {"answer": ""},
        {"input_tokens": -1},
        {"output_tokens": -1},
        {"arguments": {"unexpected": "x"}},
        {"action": Action.RETRY_EXPORT},
        {"action": Action.RETRY_EXPORT, "arguments": {"export_id": ""}},
    ],
)
def test_proposal_rejects_invalid_actions(changes):
    with pytest.raises(DomainError):
        proposal(**changes)


def test_digest_binds_answer_arguments_and_evidence():
    p = proposal()
    assert p.digest == proposal().digest
    assert p.digest != replace(p, answer="Respuesta alterada").digest
    assert p.digest != replace(p, evidence=()).digest
    assert p.digest != replace(p, action=Action.ESCALATE).digest


@pytest.mark.parametrize(
    "action,expected", [(Action.REPLY, Status.RESOLVED), (Action.ESCALATE, Status.ESCALATED)]
)
def test_approval_is_idempotent_and_completion_has_expected_status(action, expected):
    ticket = Ticket("tenant", "Asunto", "Texto")
    p = proposal(action=action)
    ticket.propose(p)
    assert ticket.decide(supervisor(), p.digest, True)
    assert not ticket.decide(supervisor(), p.digest, True)
    ticket.finish()
    assert ticket.status == expected
    assert not ticket.decide(supervisor(), p.digest, True)


def test_operator_and_other_tenant_cannot_approve():
    ticket = Ticket("tenant", "Asunto", "Texto")
    p = proposal()
    ticket.propose(p)
    for actor in [replace(supervisor(), role=Role.OPERATOR), supervisor("other")]:
        with pytest.raises(Forbidden):
            ticket.decide(actor, p.digest, True)
    with pytest.raises(Conflict):
        ticket.decide(supervisor(), "0" * 64, True)
    assert ticket.status == Status.REVIEW


def test_rejection_is_final_and_repeatable():
    ticket = Ticket("tenant", "Asunto", "Texto")
    p = proposal()
    ticket.propose(p)
    assert ticket.decide(supervisor(), p.digest, False)
    assert not ticket.decide(supervisor(), p.digest, False)
    with pytest.raises(Conflict):
        ticket.decide(supervisor(), p.digest, True)
    with pytest.raises(Conflict):
        ticket.finish()


def test_invalid_transitions_and_export_binding():
    ticket = Ticket("tenant", "Asunto", "Texto", export_id="a")
    with pytest.raises(Conflict):
        ticket.finish()
    with pytest.raises(Conflict):
        ticket.decide(supervisor(), "0" * 64, True)
    with pytest.raises(DomainError):
        ticket.propose(proposal(action=Action.RETRY_EXPORT, arguments={"export_id": "b"}))
    ticket.propose(proposal())
    with pytest.raises(Conflict):
        ticket.propose(proposal())


def test_sla_evaluation_states_and_deadlines():
    base_now = utcnow()
    ticket = Ticket("tenant", "Corte de servicio", "Urgente", priority="high", created_at=base_now)

    # Dentro del margen amplio (quedan 3h de una ventana de 4h) -> ok
    eval_ok = sla_evaluation(ticket, now=base_now + timedelta(hours=1))
    assert eval_ok["sla_status"] == "ok"
    assert eval_ok["remaining_seconds"] == 3 * 3600

    # En el último 25% de la ventana de 4h (queda <= 1h) -> at_risk
    eval_risk = sla_evaluation(ticket, now=base_now + timedelta(hours=3, minutes=15))
    assert eval_risk["sla_status"] == "at_risk"
    assert eval_risk["remaining_seconds"] == 45 * 60

    # Vencido -> breached
    eval_breached = sla_evaluation(ticket, now=base_now + timedelta(hours=4, minutes=5))
    assert eval_breached["sla_status"] == "breached"
    assert eval_breached["remaining_seconds"] == -300

    # Resuelto -> completed aunque haya pasado la fecha límite
    ticket.propose(proposal())
    ticket.decide(supervisor(), ticket.proposal.digest, True)
    ticket.finish()
    eval_done = sla_evaluation(ticket, now=base_now + timedelta(hours=10))
    assert eval_done["sla_status"] == "completed"


@pytest.mark.parametrize(
    ("priority", "hours", "threshold"),
    [("high", 4, 3600), ("normal", 24, 21600), ("low", 72, 64800), ("unknown", 24, 21600)],
)
def test_sla_threshold_is_a_quarter_of_the_priority_window(priority, hours, threshold):
    assert sla_window_hours(priority) == hours
    assert sla_at_risk_seconds(priority) == threshold


def test_sla_boundaries_and_running_clock():
    now = utcnow()
    hour, second = timedelta(hours=1), timedelta(seconds=1)

    def state(**changes):
        ticket = Ticket("tenant", "Caso", "Detalle", created_at=now - hour, **changes)
        return sla_evaluation(ticket, now=now)

    # The threshold follows the priority even when due_at stretched the deadline: inclusive.
    assert state(priority="high", due_at=now + hour)["sla_status"] == "at_risk"
    assert state(priority="high", due_at=now + hour + second)["sla_status"] == "ok"
    assert state(priority="normal", due_at=now + 6 * hour)["sla_status"] == "at_risk"
    assert state(priority="low", due_at=now + 18 * hour)["sla_status"] == "at_risk"
    # Zero remaining seconds, even after truncating half a missed second, is at_risk.
    assert state(due_at=now)["remaining_seconds"] == 0
    assert state(due_at=now)["sla_status"] == "at_risk"
    assert state(due_at=now - timedelta(milliseconds=500))["sla_status"] == "at_risk"
    assert state(due_at=now - second)["sla_status"] == "breached"
    # Waiting for the customer, escalated or failed cases keep consuming their window.
    for status in (Status.WAITING, Status.ESCALATED, Status.FAILED, Status.REVIEW, Status.APPROVED):
        assert state(status=status, due_at=now - second)["sla_status"] == "breached"
    for status in (Status.RESOLVED, Status.CONFIRMED, Status.REJECTED):
        assert state(status=status, due_at=now - second)["sla_status"] == "completed"
    # Without due_at the deadline is created_at plus the priority window.
    assert state(priority="high")["deadline"] == now + 3 * hour
    assert state(priority="unknown")["deadline"] == now + 23 * hour
