from __future__ import annotations

from typing import Any, Callable, Literal, Optional, TypedDict
from pydantic import BaseModel, Field

from src.planner.schema import Plan

RiskTier = Literal["low", "medium", "high", "refuse"]
Route = Literal["auto_execute", "human_confirm", "refuse"]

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
    query: str
    context: Optional[str]
    workspace_root: Optional[str]

    plan: Optional[Plan]
    clarification_needed: Optional[str]

    risk_tier: Optional[RiskTier]
    risk_reason: Optional[str]

    route: Optional[Route]

    human_approved: Optional[bool]
    approval_hook: Optional[ApprovalHook]
    use_interrupt: Optional[bool]

    results: list[StepResult]
    escalated_step_ids: list[int]

    replan_count: Optional[int]
    replan_context: Optional[str]

    audit_entries: list[dict[str, Any]]

    final_message: Optional[str]
