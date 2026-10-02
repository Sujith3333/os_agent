"""
Shared state object passed between every node in the LangGraph graph.

Kept as a single TypedDict so every node's signature is
`def node(state: AgentState) -> dict` (LangGraph merges the returned dict
into state), which keeps nodes easy to unit test in isolation.
"""

from __future__ import annotations

from typing import Any, Callable, Literal, Optional, TypedDict
from pydantic import BaseModel, Field

from src.planner.schema import Plan

RiskTier = Literal["low", "medium", "high", "refuse"]
Route = Literal["auto_execute", "human_confirm", "refuse"]

# Injected callback: takes the rendered preview string, returns approve/decline.
# Defaults to fail-closed (declines) inside human_confirm_node if not provided.
ApprovalHook = Callable[[str], bool]


class StepResult(BaseModel):
    step_id: int
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    resolved_args: dict[str, Any] = Field(default_factory=dict)
    status: Literal["success", "failed", "skipped"] = "failed"
    verified: bool = False
    attempts: int = 1
    error: Optional[str] = None
    output: dict[str, Any] = Field(default_factory=dict)
    message: Optional[str] = None


class AgentState(TypedDict, total=False):
    # input
    query: str
    context: Optional[str]
    workspace_root: Optional[str]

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
    approval_hook: Optional[ApprovalHook]

    # executor / verifier output
    results: list[StepResult]
    escalated_step_ids: list[int]

    # audit
    audit_entries: list[dict[str, Any]]

    # final response surfaced to the user
    final_message: Optional[str]
