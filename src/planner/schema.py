from enum import Enum
from typing import Any, Optional
from pydantic import BaseModel, Field, field_validator


class RiskHint(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    UNKNOWN = "unknown"


class ToolName(str, Enum):
    # -- File Manager Tools ------------------------------
    LIST_FILES = "list_files"
    CREATE_FOLDER = "create_folder"
    CREATE_FILE = "create_file"
    READ_FILE = "read_file"
    RENAME_ITEM = "rename_item"
    MOVE_FILE = "move_file"
    OPEN_APPLICATION = "open_application"
    OPEN_FILE = "open_file"
    SEARCH_FILES = "search_files"
    GET_FILE_METADATA = "get_file_metadata"
    ORGANIZE_FILES_BY_TYPE = "organize_files_by_type"
    FIND_DUPLICATES = "find_duplicates"
    DELETE_FILE = "delete_file"

    # -- Process Manager Tools ----------------
    LIST_RUNNING_PROCESSES = "list_running_processes"
    FIND_PROCESSES_BY_NAME = "find_processes_by_name"
    LAUNCH_APPLICATION = "launch_application"
    KILL_PROCESS_BY_PID = "kill_process_by_pid"

    # -- System Monitor Tools -------------------
    GET_CPU_USAGE = "get_cpu_usage"
    GET_RAM_USAGE = "get_ram_usage"
    GET_DISK_USAGE = "get_disk_usage"
    GET_TOP_RESOURCE_PROCESSES = "get_top_resource_processes"
    GET_SYSTEM_HEALTH_SUMMARY = "get_system_health_summary"


class PlanStep(BaseModel):
    step_id: int
    tool: ToolName = Field(..., description="Tool to call")
    args: dict[str, Any] = Field(default_factory=dict, description="Arguments for the tool call, matching that tool's schema")
    reason: str = Field(..., description="Short justification for this step taken by the model")
    risk_hint: RiskHint = Field(default=RiskHint.UNKNOWN, description="Model's own guess at risk tier (advisory only, not trusted)")

    @field_validator("reason")
    @classmethod
    def reason_not_empty(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("reason must not be empty")
        return v.strip()


class Plan(BaseModel):
    query: str = Field(..., description="User Query")
    steps: list[PlanStep] = Field(default_factory=list)
    clarification_needed: Optional[str] = Field(default=None)

    @field_validator("steps")
    @classmethod
    def cap_step_count(cls, v: list[PlanStep]) -> list[PlanStep]:
        if len(v) > 20:
            raise ValueError("Plan exceeds max allowed steps (20)")
        return v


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