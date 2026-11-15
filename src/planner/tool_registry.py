from __future__ import annotations

import re

from .schema import Plan

REF_PATTERN = re.compile(r"^\$step_(\d+)\.output\.(\w+)$")

GROUNDING_REQUIREMENTS: dict[str, dict[str, list[str]]] = {
    "kill_process_by_pid": {
        "grounded_args": ["pid"],
        "acceptable_sources": ["find_processes_by_name", "list_running_processes"],
    },
    "delete_file": {
        "grounded_args": [],
        "acceptable_sources": ["search_files", "list_files", "find_duplicates"],
    },
    "rename_item": {
        "grounded_args": [],
        "acceptable_sources": [],
    },
    "get_process_details": {
        "grounded_args": ["pid"],
        "acceptable_sources": ["find_processes_by_name", "list_running_processes"],
    },
}

def is_reference(value: object) -> bool:
    return isinstance(value, str) and bool(REF_PATTERN.match(value))

def parse_reference(value: str) -> tuple[int, str] | None:
    """Returns (source_step_id, field_name) or None if not a valid reference."""
    m = REF_PATTERN.match(value)
    if not m:
        return None
    return int(m.group(1)), m.group(2)

def validate_plan_dependencies(plan: Plan) -> list[str]:
    """
    Deterministic, code-level check (no LLM). Returns a list of violation
    messages; empty list means the plan is structurally well-formed.

    Checks:
      1. Mandatory grounded args (e.g. 'pid' for kill_process_by_pid) must be
         a $step_N reference, not a literal value.
      2. If ANY argument uses a $step_N reference, verifies that:
         - The referenced step exists and executes BEFORE this step.
         - If the tool specifies acceptable_sources, the referenced step's tool
           must be in that whitelist.
      3. Literal strings for non-mandatory args (e.g. delete_file with a direct
         file path specified by the user) are permitted directly and guarded
         downstream by Path Guard and Human-in-the-Loop confirmation.
    """
    violations: list[str] = []
    steps_by_id = {s.step_id: s for s in plan.steps}

    for step in plan.steps:
        reqs = GROUNDING_REQUIREMENTS.get(step.tool.value)
        if not reqs:
            continue

        for arg_name in reqs.get("grounded_args", []):
            value = step.args.get(arg_name)
            if not is_reference(value):
                violations.append(
                    f"step {step.step_id} ({step.tool.value}): arg '{arg_name}' "
                    f"must reference a prior lookup step's output "
                    f"(e.g. '$step_1.output.pid'), got literal value {value!r}. "
                    f"Acceptable source tools: {reqs['acceptable_sources']}"
                )

        for arg_name, value in step.args.items():
            if is_reference(value):
                source_step_id, _field = parse_reference(value)  # type: ignore[arg-type]
                source_step = steps_by_id.get(source_step_id)

                if source_step is None:
                    violations.append(
                        f"step {step.step_id} ({step.tool.value}): arg '{arg_name}' "
                        f"references step {source_step_id}, which does not exist in this plan"
                    )
                elif source_step.step_id >= step.step_id:
                    violations.append(
                        f"step {step.step_id} ({step.tool.value}): arg '{arg_name}' "
                        f"references step {source_step_id}, which does not come before it"
                    )
                elif reqs.get("acceptable_sources") and source_step.tool.value not in reqs["acceptable_sources"]:
                    violations.append(
                        f"step {step.step_id} ({step.tool.value}): arg '{arg_name}' "
                        f"references step {source_step_id} ({source_step.tool.value}), "
                        f"which is not an acceptable source. Expected one of: "
                        f"{reqs['acceptable_sources']}"
                    )

    return violations
