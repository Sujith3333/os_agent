"""
Shared state object passed between every node in the LangGraph graph.

Kept as a single TypedDict so every node's signature is
`def node(state: AgentState) -> dict` (LangGraph merges the returned dict
into state), which keeps nodes easy to unit test in isolation.
"""

from __future__ import annotations

from typing import Any, Literal, Optional, TypedDict

from src.planner.schema import Plan

RiskTier = Literal["low", "medium", "high", "refuse"]
Route = Literal["auto_execute", "human_confirm", "refuse"]


class StepResult(TypedDict):
    step_id: int
    tool: str
    args: dict[str, Any]
    status: Literal["success", "failed", "skipped"]
    verified: bool
    attempts: int
    error: Optional[str]


class AgentState(TypedDict, total=False):
    # input
    query: str
    context: Optional[str]

    # planner output
    plan: Optional[Plan]
    clarification_needed: Optional[str]

    # risk classifier output
    risk_tier: Optional[RiskTier]
    risk_reason: Optional[str]

    # router decision
    route: Optional[Route]

    # human confirm
    human_approved: Optional[bool]

    # executor / verifier output
    results: list[StepResult]

    # audit
    audit_entries: list[dict[str, Any]]

    # final response surfaced to the user
    final_message: Optional[str]
