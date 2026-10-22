"""Read-only evaluation of recorded operations, not fabricated agent traces."""

import asyncio
import json
import os

from sqlalchemy import select

from supportops.domain.model import Action, DomainError, Evidence, Status
from supportops.infrastructure.models import WebhookReceiptRow


def evaluate_case(
    db,
    tenant_id,
    ticket_id,
    expected_action,
    expected_export=None,
    judge=None,
    reference="",
    reference_answer="",
    expected_calls=None,
):
    os.environ["RAGAS_DO_NOT_TRACK"] = "true"
    from ragas.messages import AIMessage, HumanMessage, ToolCall, ToolMessage
    from ragas.metrics.collections import ToolCallAccuracy

    with db(tenant_id) as work:
        ticket = work.tickets.get(ticket_id)
        results = work.cases.results(ticket_id)
        messages = work.cases.messages(ticket_id, public_only=True)
        trace = [HumanMessage(content=ticket.subject + "\n" + ticket.body)]
        proofs = []
        for result in results:
            action = result["action"]
            effect = any(m["id"] == result.get("message_id") for m in messages)
            if action == Action.RETRY_EXPORT:
                try:
                    _, checksum = work.operations.artifact(result["export_id"])
                    effect = effect and checksum == result["artifact_sha256"]
                except DomainError:
                    effect = False
            if action == Action.RETRY_WEBHOOK:
                receipt = work.session.scalar(
                    select(WebhookReceiptRow).where(
                        WebhookReceiptRow.tenant_id == tenant_id,
                        WebhookReceiptRow.receipt == result.get("receipt"),
                    )
                )
                effect = (
                    effect
                    and receipt is not None
                    and receipt.payload.get("export_id") == result["export_id"]
                )
            if action == Action.ESCALATE:
                effect = effect and bool(result.get("assignee")) and bool(result.get("due_at"))
                if result is results[-1]:
                    effect = (
                        effect
                        and ticket.assigned_to == result.get("assignee")
                        and ticket.team == result.get("team")
                        and ticket.due_at is not None
                    )
            proofs.append({"action": action, "effect_verified": bool(effect)})

        def append_operation(result):
            arguments = {"export_id": result["export_id"]} if "export_id" in result else {}
            trace.append(
                AIMessage(
                    content="Operación autorizada y registrada por el backend",
                    tool_calls=[ToolCall(name=result["action"], args=arguments)],
                )
            )
            trace.append(ToolMessage(content=json.dumps(result, ensure_ascii=False)))

        # Public messages are chronological. A recorded operation and its reply are
        # committed atomically; interleave them so clarification precedes later actions.
        operation_messages = {result.get("message_id"): result for result in results}
        seen = set()
        for message in messages:
            if message["id"] in operation_messages:
                append_operation(operation_messages[message["id"]])
                seen.add(message["id"])
            message_type = (
                HumanMessage
                if message["author_id"] == ticket.requester_id
                and message["id"] not in operation_messages
                else AIMessage
            )
            trace.append(message_type(content=message["body"]))
        for result in results:
            if result.get("message_id") not in seen:
                append_operation(result)
        expected = (
            [ToolCall(**call) for call in expected_calls]
            if expected_calls is not None
            else [
                ToolCall(
                    name=str(expected_action),
                    args={"export_id": expected_export} if expected_export else {},
                )
            ]
        )
        with asyncio.Runner() as runner:
            tool_score = float(
                runner.run(
                    ToolCallAccuracy().ascore(user_input=trace, reference_tool_calls=expected)
                ).value
            )
        expected_states = {
            Action.ASK_CUSTOMER: {Status.WAITING},
            Action.ESCALATE: {Status.ESCALATED},
        }.get(Action(expected[-1].name), {Status.RESOLVED, Status.CONFIRMED})
        state_matches = ticket.status in expected_states
        report = {
            "case_id": ticket_id,
            "case_status": str(ticket.status),
            "provider": ticket.proposal.provider if ticket.proposal else None,
            "scope": "Recorded, human-authorized backend operations. This is not an autonomous agent benchmark. References are supplied by the evaluator.",
            "ragas_tool_call_accuracy": tool_score,
            "operation_count_matches": len(results) == len(expected),
            "workflow_state_matches": state_matches,
            "effects": proofs,
            "business_goal_verified": bool(results)
            and len(results) == len(expected)
            and state_matches
            and tool_score == 1
            and all(p["effect_verified"] for p in proofs),
            "judge": None,
        }
        if judge and ticket.proposal:
            retrieval = next(
                (
                    step.get("evidence")
                    for step in ticket.investigation
                    if step["tool"] == "search_knowledge"
                ),
                None,
            )
            contexts = (
                [Evidence(**e) for e in json.loads(retrieval)]
                if retrieval
                else list(ticket.proposal.evidence)
            )
            report["judge"] = judge.score_resolution(
                ticket.subject + "\n" + ticket.body,
                ticket.proposal.answer,
                list(ticket.proposal.evidence),
                trace,
                reference,
                reference_answer,
                contexts,
            )
        return report
