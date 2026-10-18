"""Deterministic constraints shared by execution use cases and offline evaluations."""

from dataclasses import replace

from supportops.domain.model import Action, DomainError, Evidence, Proposal


def constrain_proposal(
    proposal: Proposal, evidence: list[Evidence], facts: dict[str, str]
) -> Proposal:
    known = {item.id for item in evidence}
    if any(item.id not in known for item in proposal.evidence):
        raise DomainError("El modelo devolvió una referencia desconocida")
    disallowed = (
        proposal.category in {"permissions", "other"}
        and proposal.action != Action.ASK_CUSTOMER
        or (
            proposal.action == Action.RETRY_EXPORT
            and (facts.get("export_status") != "failed" or proposal.category != "export")
        )
        or (
            proposal.action == Action.RETRY_WEBHOOK
            and (facts.get("export_status") != "completed" or proposal.category != "webhook")
        )
        or (not proposal.evidence and proposal.action not in {Action.ESCALATE, Action.ASK_CUSTOMER})
    )
    return replace(proposal, action=Action.ESCALATE, arguments={}) if disallowed else proposal
