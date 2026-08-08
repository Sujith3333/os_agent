"""
Structured output schema for the Planner node.

The Planner LLM (GLM-4.7-Flash via Cloudflare Workers AI) is forced to emit
JSON matching this schema. Nothing downstream (Risk Classifier, Router,
Executor) ever parses free-form text from the model -- only this schema.
"""

from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator


class RiskHint(str, Enum):
    """
    The Planner's own guess at risk level. This is NOT trusted -- the
    deterministic Risk Classifier re-derives the real risk tier from the
    tool name + args. risk_hint is only used for logging / model eval,
    never for routing decisions.
    """
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    UNKNOWN = "unknown"


class ToolName(str, Enum):
    """
    Enumerated, closed set of tools the Planner is allowed to reference.
    Keeping this as an Enum (rather than a free string) means the model
    cannot invent a tool name that doesn't exist in the Executor.
    """
    LIST_FILES = "list_files"
    READ_FILE = "read_file"
    MOVE_FILE = "move_file"
    COPY_FILE = "copy_file"
    DELETE_FILE = "delete_file"
    LIST_PROCESSES = "list_processes"
    KILL_PROCESS = "kill_process"
    GET_SYSTEM_INFO = "get_system_info"


class PlanStep(BaseModel):
    step_id: int = Field(..., description="1-indexed order of execution")
    tool: ToolName = Field(..., description="Exact tool to call")
    args: dict[str, Any] = Field(
        default_factory=dict,
        description="Arguments for the tool call, matching that tool's schema",
    )
    reason: str = Field(
        ..., description="Short natural-language justification for this step"
    )
    risk_hint: RiskHint = Field(
        default=RiskHint.UNKNOWN,
        description="Model's own guess at risk tier (advisory only, not trusted)",
    )

    @field_validator("reason")
    @classmethod
    def reason_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("reason must not be empty")
        return v.strip()


class Plan(BaseModel):
    query: str = Field(..., description="The original user query this plan answers")
    steps: list[PlanStep] = Field(
        default_factory=list,
        description="Ordered list of steps to execute. Empty if the query "
        "needs clarification or cannot be fulfilled with available tools.",
    )
    clarification_needed: Optional[str] = Field(
        default=None,
        description="If non-null, the Planner is asking the user a clarifying "
        "question instead of proposing steps. steps should be empty in this case.",
    )

    @field_validator("steps")
    @classmethod
    def cap_step_count(cls, v: list[PlanStep]) -> list[PlanStep]:
        if len(v) > 20:
            raise ValueError("Plan exceeds max allowed steps (20)")
        return v


# JSON Schema handed to Cloudflare's response_format (OpenAI-compatible JSON mode).
# Kept hand-written (rather than Plan.model_json_schema()) so we control exactly
# what's sent over the wire and avoid pydantic's $defs/$ref indirection, which
# some open-weight models handle poorly in strict JSON mode.
PLAN_JSON_SCHEMA: dict[str, Any] = {
    "name": "plan_response",
    "strict": True,
    "schema": {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "steps": {
                "type": "array",
                "maxItems": 20,
                "items": {
                    "type": "object",
                    "properties": {
                        "step_id": {"type": "integer"},
                        "tool": {"type": "string", "enum": [t.value for t in ToolName]},
                        "args": {"type": "object"},
                        "reason": {"type": "string"},
                        "risk_hint": {
                            "type": "string",
                            "enum": [r.value for r in RiskHint],
                        },
                    },
                    "required": ["step_id", "tool", "args", "reason", "risk_hint"],
                    "additionalProperties": False,
                },
            },
            "clarification_needed": {"type": ["string", "null"]},
        },
        "required": ["query", "steps", "clarification_needed"],
        "additionalProperties": False,
    },
}
