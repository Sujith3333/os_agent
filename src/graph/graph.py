from __future__ import annotations

import asyncio
import json
from typing import Any

from langgraph.graph import END, StateGraph

from src.verifier import MAX_ATTEMPTS

from .nodes import (
    audit_node,
    auto_execute_node,
    close_singletons,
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

MAX_REPLANS = 1

def route_after_verifier(state: AgentState) -> str:
    """
    1. Retry <=MAX_ATTEMPTS if any step failed/wasn't verified and still has
       mechanical retry budget (retrying the exact same tool).
    2. If mechanical retries are exhausted and replan budget remains, trigger
       dynamic replanning (looping back to planner with failure context).
    3. Otherwise proceed to audit.
    """
    results = state.get("results", [])
    needs_retry = any(
        (r["status"] != "success" or not r["verified"])
        and r["attempts"] < MAX_ATTEMPTS
        and r["status"] != "skipped"
        for r in results
    )
    if needs_retry:
        return "retry"

    escalated = state.get("escalated_step_ids", [])
    has_failure = escalated or any(r["status"] != "success" or not r["verified"] for r in results)
    replan_count = state.get("replan_count", 0) or 0
    if has_failure and replan_count < MAX_REPLANS:
        return "replan"

    return "done"


# ---- graph construction -----------------------------------------------------


def build_graph(checkpointer: Any = None):
    """
    Constructs and compiles the LangGraph StateGraph. Call this once at
    process startup and reuse the compiled graph across requests.
    """
    graph = StateGraph(AgentState)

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

    graph.add_conditional_edges(
        "planner",
        route_after_planner,
        {
            "audit": "audit",
            "continue": "risk_classifier",
        },
    )

    graph.add_edge("risk_classifier", "router")

    graph.add_conditional_edges(
        "router",
        route_after_router,
        {
            "auto_execute": "auto_execute",
            "human_confirm": "human_confirm",
            "refuse": "refuse",
        },
    )

    graph.add_edge("auto_execute", "executor")

    graph.add_conditional_edges(
        "human_confirm",
        route_after_confirm,
        {
            "approved": "executor",
            "declined": "refuse",
        },
    )

    graph.add_edge("executor", "verifier")

    graph.add_conditional_edges(
        "verifier",
        route_after_verifier,
        {
            "retry": "executor",
            "replan": "planner",
            "done": "audit",
        },
    )

    graph.add_edge("refuse", "audit")

    graph.add_edge("audit", END)

    return graph.compile(checkpointer=checkpointer)


# Module-level compiled graph. NOTE: planner_node is async (it awaits the
# Cloudflare HTTP call), so this graph must be invoked with `.ainvoke(...)`,
# not `.invoke(...)`. LangGraph runs any sync nodes fine under ainvoke too.
#
#   from src.graph.graph import agent_graph
#   result = await agent_graph.ainvoke({"query": "delete temp files older than 30 days"})
agent_graph = build_graph()

async def _smoke_test() -> None:
    result = await agent_graph.ainvoke(
        {"query": "list the files in my Downloads folder", "context": None}
    )
    print(json.dumps(result.get("final_message"), indent=2))

    # Clean up the pooled Planner's and Summarizer's HTTP clients on shutdown.
    await close_singletons()


if __name__ == "__main__":
    asyncio.run(_smoke_test())
