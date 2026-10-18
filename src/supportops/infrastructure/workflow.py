from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from supportops.application.services import SupportService


class WorkflowState(TypedDict, total=False):
    tenant_id: str
    ticket_id: str
    digest: str
    approved: bool
    result: dict[str, str]


def build_workflow(service: SupportService, checkpointer):
    def investigate(state: WorkflowState):
        return {"digest": service.investigate(state["tenant_id"], state["ticket_id"])}

    def review(state: WorkflowState):
        decision = interrupt({"ticket_id": state["ticket_id"], "digest": state["digest"]})
        return {"approved": decision is True}

    def execute(state: WorkflowState):
        # Resume input alone never grants permission: the use case rechecks the aggregate.
        digest = service.approved_digest(state["tenant_id"], state["ticket_id"])
        return {"result": service.execute(state["tenant_id"], state["ticket_id"], digest)}

    graph = StateGraph(WorkflowState)
    graph.add_node("investigate", investigate)
    graph.add_node("review", review)
    graph.add_node("execute", execute)
    graph.add_edge(START, "investigate")
    graph.add_edge("investigate", "review")
    graph.add_conditional_edges("review", lambda s: "execute" if s["approved"] else END)
    graph.add_edge("execute", END)
    return graph.compile(checkpointer=checkpointer)
