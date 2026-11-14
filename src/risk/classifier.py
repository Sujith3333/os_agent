from __future__ import annotations

import logging

from src.planner.schema import Plan
from src.planner.tool_registry import is_reference, validate_plan_dependencies

from .denylist import is_protected_path
from .path_guard import PathTraversalError, resolve_workspace_path

logger = logging.getLogger("risk.classifier")

RISK_ORDER = ["low", "medium", "high", "refuse"]

TOOL_RISK_TIERS: dict[str, str] = {
    "list_files": "low",
    "create_folder": "low",
    "create_file": "low",
    "write_file": "medium",
    "read_file": "low",
    "copy_file": "low",
    "rename_item": "medium",
    "move_file": "medium",
    "zip_files": "low",
    "unzip_file": "medium",
    "search_files": "low",
    "search_file_content": "low",
    "count_lines_and_words": "low",
    "compare_files": "low",
    "open_application": "medium",
    "open_file": "low",
    "get_file_metadata": "low",
    "organize_files_by_type": "medium",
    "find_duplicates": "low",
    "delete_file": "high",
    "list_running_processes": "low",
    "find_processes_by_name": "low",
    "get_process_details": "low",
    "launch_application": "medium",
    "kill_process_by_pid": "high",
    "get_cpu_usage": "low",
    "get_ram_usage": "low",
    "get_disk_usage": "low",
    "get_top_resource_processes": "low",
    "get_system_health_summary": "low",
    "calculate": "low",
}

PATH_ARGS: dict[str, list[str]] = {
    "list_files": ["path"],
    "create_folder": ["path", "name"],
    "create_file": ["path", "name"],
    "write_file": ["path"],
    "read_file": ["path"],
    "copy_file": ["src", "dst"],
    "rename_item": ["path", "new_name"],
    "move_file": ["src", "dst"],
    "zip_files": ["paths", "output_zip"],
    "unzip_file": ["zip_path", "extract_to"],
    "search_files": ["path"],
    "search_file_content": ["path"],
    "count_lines_and_words": ["path"],
    "compare_files": ["path1", "path2"],
    "open_file": ["path"],
    "get_file_metadata": ["path"],
    "organize_files_by_type": ["path"],
    "find_duplicates": ["path"],
    "delete_file": ["file_name"],
}

class RiskResult:
    def __init__(self, tier: str, reasons: list[str]) -> None:
        self.tier = tier
        self.reasons = reasons

    def __repr__(self) -> str:
        return f"RiskResult(tier={self.tier!r}, reasons={self.reasons!r})"

def _escalate(current: str, candidate: str) -> str:
    return candidate if RISK_ORDER.index(candidate) > RISK_ORDER.index(current) else current

def classify(plan: Plan, workspace_root: str) -> RiskResult:
    """
    Returns the overall risk tier for `plan` plus human-readable reasons.
    Tier is the MAX severity across all steps -- one high-risk step makes
    the whole plan high-risk, since your Router/Confirm gate the plan as
    a unit (see graph.py).
    """
    reasons: list[str] = []
    tier = "low"

    violations = validate_plan_dependencies(plan)
    if violations:
        logger.warning("Plan rejected by structural dependency validation: %s", violations)
        return RiskResult(tier="refuse", reasons=violations)

    for step in plan.steps:
        base = TOOL_RISK_TIERS.get(step.tool.value, "high")
        tier = _escalate(tier, base)

        for arg_name in PATH_ARGS.get(step.tool.value, []):
            value = step.args.get(arg_name)
            if value is None:
                continue

            target_values = value if isinstance(value, list) else [value]
            for val in target_values:
                if not isinstance(val, str) or is_reference(val):
                    continue

                try:
                    resolve_workspace_path(workspace_root, val)
                except PathTraversalError as exc:
                    logger.warning(
                        "Step %d (%s) path guard violation: %s",
                        step.step_id, step.tool.value, exc
                    )
                    reasons.append(
                        f"step {step.step_id} ({step.tool.value}): {exc}"
                    )
                    tier = "refuse"

    if not reasons:
        reasons.append(f"classified from {len(plan.steps)} step(s), highest tool tier = {tier}")

    logger.info("Plan risk classified as '%s' (reasons: %s)", tier, reasons)
    return RiskResult(tier=tier, reasons=reasons)
