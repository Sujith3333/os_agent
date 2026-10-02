"""
Graph initialization and construction for the OS agent.

Wiring matches the architecture diagram, plus a bounded retry loop from
Verifier back to Executor (<=2 attempts per step, per your diagram's
"On failure: retry <=2, else escalate to human" note):

  Planner -> Risk Classifier -> Router -> {Auto-Execute, Human Confirm, Refuse}
                                              |              |
                                       Tool Executor <--- (if approved)
                                              |         ^
                                          Verifier ------ (retry <=2 attempts)
                                              |
                                        Audit Log & Response -> END

Refuse and "human declined" both skip the Executor and go straight to Audit.
Escalation after exhausted retries does NOT loop forever -- it proceeds to
Audit with the escalated step IDs recorded, and the failure surfaced in
final_message for manual follow-up.
"""

from __future__ import annotations

from langgraph.graph import END, StateGraph

from src.verifier import MAX_ATTEMPTS

from .nodes import (
    audit_node,
    auto_execute_node,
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
    """
    direct_answer / clarification_needed -> straight to Audit (still logged,
    no Summarizer call since final_message is already set and results=[]).
    steps -> continue into the full safety pipeline.
    """
    if state.get("plan") and (
        state["plan"].direct_answer or state["plan"].clarification_needed
    ):
        return "audit"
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


def route_after_verifier(state: AgentState) -> str:
    """
    Retry <=MAX_ATTEMPTS if any step failed/wasn't verified and still has
    retry budget; otherwise proceed to audit (with escalated step IDs
    already recorded by verifier_node, if any exhausted their retries).
    """
    results = state.get("results", [])
    needs_retry = any(
        (r["status"] != "success" or not r["verified"])
        and r["attempts"] < MAX_ATTEMPTS
        and r["status"] != "skipped"
        for r in results
    )
    return "retry" if needs_retry else "done"


# ---- graph construction -----------------------------------------------------


def build_graph():
    """
    Constructs and compiles the LangGraph StateGraph. Call this once at
    process startup and reuse the compiled graph across requests.
    """
    graph = StateGraph(AgentState)

    # Register nodes
    graph.add_node("planner", planner_node)
    graph.add_node("risk_classifier", risk_classifier_node)
    graph.add_node("router", router_node)
    graph.add_node("auto_execute", auto_execute_node)
    graph.add_node("human_confirm", human_confirm_node)
    graph.add_node("refuse", refuse_node)
    graph.add_node("executor", executor_node)
    graph.add_node("verifier", verifier_node)
    graph.add_node("audit", audit_node)

    graph.set_entry_point("planner")

    # Planner -> (direct_answer/clarification -> audit) | (steps -> risk_classifier)
    graph.add_conditional_edges(
        "planner",
        route_after_planner,
        {
            "audit": "audit",
            "continue": "risk_classifier",
        },
    )

    graph.add_edge("risk_classifier", "router")

    # Router -> auto_execute | human_confirm | refuse
    graph.add_conditional_edges(
        "router",
        route_after_router,
        {
            "auto_execute": "auto_execute",
            "human_confirm": "human_confirm",
            "refuse": "refuse",
        },
    )

    # Auto-execute is routing-only (no gate) -- straight through to executor.
    graph.add_edge("auto_execute", "executor")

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

    # Verifier -> retry (back to executor, bounded by MAX_ATTEMPTS) | done (audit)
    graph.add_conditional_edges(
        "verifier",
        route_after_verifier,
        {
            "retry": "executor",
            "done": "audit",
        },
    )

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

    # Clean up the pooled Planner's and Summarizer's HTTP clients on shutdown.
    from src.graph.nodes import _planner, _summarizer
    await _planner.aclose()
    await _summarizer.aclose()


if __name__ == "__main__":
    import asyncio

    asyncio.run(_smoke_test())
