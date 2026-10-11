from dataclasses import replace

import pytest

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
