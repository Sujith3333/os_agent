"""
Structured output schema for the Planner node.

The Planner LLM (GLM-4.7-Flash via Cloudflare Workers AI) is forced to emit
JSON matching this schema. Nothing downstream (Risk Classifier, Router,
Executor) ever parses free-form text from the model -- only this schema.
"""

from enum import Enum
from typing import Any, Dict, Literal, Optional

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

    Grouped by category to match tools/file_tools.py,
    tools/process_manager_tools.py, tools/system_monitor_tools.py.
    """

    # -- File Manager (tools/file_tools.py) ------------------------------
    LIST_FILES = "list_files"
    CREATE_FOLDER = "create_folder"
    CREATE_FILE = "create_file"
    WRITE_FILE = "write_file"
    READ_FILE = "read_file"
    COPY_FILE = "copy_file"
    RENAME_ITEM = "rename_item"
    MOVE_FILE = "move_file"
    ZIP_FILES = "zip_files"
    UNZIP_FILE = "unzip_file"
    SEARCH_FILES = "search_files"
    SEARCH_FILE_CONTENT = "search_file_content"
    COUNT_LINES_AND_WORDS = "count_lines_and_words"
    COMPARE_FILES = "compare_files"
    OPEN_APPLICATION = "open_application"
    OPEN_FILE = "open_file"
    GET_FILE_METADATA = "get_file_metadata"
    ORGANIZE_FILES_BY_TYPE = "organize_files_by_type"
    FIND_DUPLICATES = "find_duplicates"
    DELETE_FILE = "delete_file"

    # -- Process Manager (tools/process_manager_tools.py) ----------------
    LIST_RUNNING_PROCESSES = "list_running_processes"
    FIND_PROCESSES_BY_NAME = "find_processes_by_name"
    GET_PROCESS_DETAILS = "get_process_details"
    LAUNCH_APPLICATION = "launch_application"
    KILL_PROCESS_BY_PID = "kill_process_by_pid"

    # -- System Monitor (tools/system_monitor_tools.py) -------------------
    GET_CPU_USAGE = "get_cpu_usage"
    GET_RAM_USAGE = "get_ram_usage"
    GET_DISK_USAGE = "get_disk_usage"
    GET_TOP_RESOURCE_PROCESSES = "get_top_resource_processes"
    GET_SYSTEM_HEALTH_SUMMARY = "get_system_health_summary"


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
