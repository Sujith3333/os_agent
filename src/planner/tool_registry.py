"""
Grounding-dependency registry.

Answers your Situation 1 question: "how do I know kill_process_by_pid needs
find_processes_by_name first?" -- not by inferring it, but by declaring it
here as a structural rule, then validating every plan against it in code
(see risk/classifier.py) BEFORE the plan is ever risk-classified or shown
to a human.

Convention: a "grounded" argument must be a reference string of the form
    "$step_<N>.output.<field>"
pointing at a prior step's tool output, rather than a literal value the
Planner invented on its own.
"""

from __future__ import annotations

import re

from .schema import Plan

REF_PATTERN = re.compile(r"^\$step_(\d+)\.output\.(\w+)$")


# tool_name -> {
#   "grounded_args": args that must be a $step_N.output.field reference,
#   "acceptable_sources": tool names allowed to produce that reference,
# }
GROUNDING_REQUIREMENTS: dict[str, dict[str, list[str]]] = {
    "kill_process_by_pid": {
        "grounded_args": ["pid"],
        "acceptable_sources": ["find_processes_by_name", "list_running_processes"],
    },
    "delete_file": {
        "grounded_args": ["file_name"],
        "acceptable_sources": ["search_files", "list_files", "find_duplicates"],
    },
    "rename_item": {
        "grounded_args": [],  # path is user-specified directly; not grounded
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

    Checks two things for every step whose tool has grounding requirements:
      1. Each grounded arg is a $step_N reference, not a literal value.
      2. The referenced step ID exists, comes BEFORE this step, and its
         tool is in the acceptable_sources list.
    """
    violations: list[str] = []
    steps_by_id = {s.step_id: s for s in plan.steps}

    for step in plan.steps:
        reqs = GROUNDING_REQUIREMENTS.get(step.tool.value)
        if not reqs or not reqs["grounded_args"]:
            continue

        for arg_name in reqs["grounded_args"]:
            value = step.args.get(arg_name)

            if not is_reference(value):
                violations.append(
                    f"step {step.step_id} ({step.tool.value}): arg '{arg_name}' "
                    f"must reference a prior lookup step's output "
                    f"(e.g. '$step_1.output.pid'), got literal value {value!r}. "
                    f"Acceptable source tools: {reqs['acceptable_sources']}"
                )
                continue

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
            elif source_step.tool.value not in reqs["acceptable_sources"]:
                violations.append(
                    f"step {step.step_id} ({step.tool.value}): arg '{arg_name}' "
                    f"references step {source_step_id} ({source_step.tool.value}), "
                    f"which is not an acceptable source. Expected one of: "
                    f"{reqs['acceptable_sources']}"
                )

    return violations
