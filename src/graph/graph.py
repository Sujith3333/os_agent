"""
Graph initialization and construction for the OS agent.

Wiring matches the architecture diagram exactly:

  Planner -> Risk Classifier -> Router -> {Auto-Execute, Human Confirm, Refuse}
                                              |              |
                                       Tool Executor <--- (if approved)
                                              |
                                          Verifier
                                              |
                                        Audit Log & Response -> END

Refuse and "human declined" both skip the Executor and go straight to Audit.
"""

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

# ---- conditional edge functions -------------------------------------------


def route_after_planner(state: AgentState) -> str:
    """If the Planner asked a clarifying question, end early instead of
    continuing into risk classification with an empty/partial plan."""
    if state.get("clarification_needed"):
        return "end"
    return "continue"


def route_after_router(state: AgentState) -> str:
    """Router already computed `route`; this just surfaces it as the edge key."""
    route = state.get("route", "refuse")
    if route not in ("auto_execute", "human_confirm", "refuse"):
        return "refuse"
    return route


def route_after_confirm(state: AgentState) -> str:
    """Human either approved (-> executor) or declined/timed-out (-> refuse)."""
    return "approved" if state.get("human_approved") else "declined"


# ---- graph construction -----------------------------------------------------


def build_graph():
    """
    Constructs and compiles the LangGraph StateGraph. Call this once at
    process startup (e.g. in orchestrator.py) and reuse the compiled graph
    across requests.
    """
    graph = StateGraph(AgentState)

    # Register nodes
    graph.add_node("planner", planner_node)
    graph.add_node("risk_classifier", risk_classifier_node)
    graph.add_node("router", router_node)
    graph.add_node("human_confirm", human_confirm_node)
    graph.add_node("refuse", refuse_node)
    graph.add_node("executor", executor_node)
    graph.add_node("verifier", verifier_node)
    graph.add_node("audit", audit_node)

    graph.set_entry_point("planner")

    # Planner -> (clarification -> END) | (continue -> risk_classifier)
    graph.add_conditional_edges(
        "planner",
        route_after_planner,
        {
            "end": END,
            "continue": "risk_classifier",
        },
    )

    graph.add_edge("risk_classifier", "router")

    # Router -> auto_execute | human_confirm | refuse
    graph.add_conditional_edges(
        "router",
        route_after_router,
        {
            "auto_execute": "executor",
            "human_confirm": "human_confirm",
            "refuse": "refuse",
        },
    )

    # Human confirm -> approved (executor) | declined (refuse)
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

    # Refuse skips execution entirely but is still logged.
    graph.add_edge("refuse", "audit")

    graph.add_edge("audit", END)

    return graph.compile()


# Module-level compiled graph. NOTE: planner_node is async (it awaits the
# Cloudflare HTTP call), so this graph must be invoked with `.ainvoke(...)`,
# not `.invoke(...)`. LangGraph runs any sync nodes fine under ainvoke too.
#
#   from src.graph.graph import agent_graph
#   result = await agent_graph.ainvoke({"query": "delete temp files older than 30 days"})
agent_graph = build_graph()


async def _smoke_test() -> None:
    import json

    result = await agent_graph.ainvoke(
        {"query": "list the files in my Downloads folder", "context": None}
    )
    print(json.dumps(result.get("final_message"), indent=2))

    # Clean up the pooled Planner's HTTP client on shutdown.
    from src.graph.nodes import _planner
    await _planner.aclose()


if __name__ == "__main__":
    import asyncio

    asyncio.run(_smoke_test())
