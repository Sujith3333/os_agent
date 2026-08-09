from __future__ import annotations

from langgraph.graph import END, StateGraph
from .nodes import (
    audit_node,
    executor_node,
    human_confirm_node,
    planner_node,
    refuse_node,
    risk_classifier_node,
    router_node,
    verifier_node,
)
from .state import AgentState


def route_after_planner(state: AgentState) -> str:
    if state.get("clarification_needed"):
        return "end"
    return "continue"


def route_after_router(state: AgentState) -> str:
    route = state.get("route", "refuse")
    if route not in ("auto_execute", "human_confirm", "refuse"):
        return "refuse"
    return route


def route_after_confirm(state: AgentState) -> str:
    return "approved" if state.get("human_approved") else "declined"


def build_graph():
    graph = StateGraph(AgentState)

    graph.add_node("planner", planner_node)
    graph.add_node("risk_classifier", risk_classifier_node)
    graph.add_node("router", router_node)
    graph.add_node("human_confirm", human_confirm_node)
    graph.add_node("refuse", refuse_node)
    graph.add_node("executor", executor_node)
    graph.add_node("verifier", verifier_node)
    graph.add_node("audit", audit_node)

    graph.set_entry_point("planner")

    graph.add_conditional_edges(
        "planner",
        route_after_planner,
        {
            "continue": "risk_classifier",
            "end": END,
        },
    )

    graph.add_edge("risk_classifier", "router")

    graph.add_conditional_edges(
        "router",
        route_after_router,
        {
            "auto_execute": "executor",
            "human_confirm": "human_confirm",
            "refuse": "refuse",
        },
    )

    graph.add_conditional_edges(
        "human_confirm",
        route_after_confirm,
        {
            "approved": "executor",
            "declined": "refuse",
        },
    )

    graph.add_edge("executor", "verifier")
    graph.add_edge("verifier", "audit")
    graph.add_edge("refuse", "audit")
    graph.add_edge("audit", END)

    return graph.compile()

agent_graph = build_graph()


async def _smoke_test() -> None:
    import json

    result = await agent_graph.ainvoke(
        {"query": "list the files in my Downloads folder", "context": None}
    )
    print(json.dumps(result.get("final_message"), indent=2))

    from src.graph.nodes import _planner
    await _planner.aclose()


if __name__ == "__main__":
    import asyncio

    asyncio.run(_smoke_test())
