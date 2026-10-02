"""
Audit entry schema. One of these is written per user request, capturing
the full decision trail: what was planned, why it was risk-classified the
way it was, what route it took, and what actually happened.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field


class AuditEntry(BaseModel):
    timestamp: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    query: str
    plan_steps: list[dict[str, Any]] = Field(default_factory=list)
    risk_tier: str | None = None
    risk_reason: str | None = None
    route: str | None = None
    human_approved: bool | None = None
    results: list[dict[str, Any]] = Field(default_factory=list)
    escalated_step_ids: list[int] = Field(default_factory=list)
    final_message: str | None = None
