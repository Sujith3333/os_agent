"""
Grounding resolvers -- Situation 2.

Your concern: "the agent might approve killing a random PID it invented,
and the human has nothing real to judge." This module is the fix.

Because grounded args (e.g. kill_process_by_pid's "pid") are references
like "$step_1.output.pid" rather than literal values (see
planner/tool_registry.py + risk/classifier.py Pass 1), by the time we
reach Human Confirm we know a lookup step is *supposed* to produce that
value -- but the lookup hasn't run yet in a batch plan-and-execute flow.

So: right before rendering the confirmation preview, we execute ONLY the
referenced lookup steps (they're read-only by construction -- see
GROUNDING_REQUIREMENTS' acceptable_sources, which only ever lists
read-only tools) against the REAL system, and use the real result to:
  - substitute the actual value into the risky step's args, and
  - flag it if the lookup returned zero matches (nothing to act on) or
    multiple matches (ambiguous -- can't safely auto-pick one).

The risky step itself (kill_process_by_pid, delete_file, ...) is never
executed here -- only the safe lookup that grounds its argument.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import logging
from typing import Any, Callable

from src.planner.schema import Plan, PlanStep
from src.planner.tool_registry import is_reference, parse_reference

logger = logging.getLogger("confirm.resolvers")


@dataclass
class GroundingResult:
    arg_name: str
    source_tool: str
    matches: list[dict[str, Any]] = field(default_factory=list)

    @property
    def exists(self) -> bool:
        return len(self.matches) > 0

    @property
    def ambiguous(self) -> bool:
        return len(self.matches) > 1

    @property
    def resolved_value(self) -> Any | None:
        """Only meaningful when there's exactly one match."""
        return self.matches[0].get("_field_value") if len(self.matches) == 1 else None


# --- read-only live lookups -------------------------------------------------
# Reuses the SAME real tool implementations the Executor calls (via
# TOOL_MAP), rather than maintaining a second copy of this logic. This
# closes a gap from an earlier version of this file: grounding and
# execution could silently disagree about "current state" if they used
# different implementations. Now there's exactly one.

from src.executor.tools import TOOL_MAP  # noqa: E402


def _call_lookup_tool(tool_name: str, args: dict[str, Any]) -> list[dict[str, Any]]:
    langchain_tool = TOOL_MAP.get(tool_name)
    if langchain_tool is None:
        return []

    tool_call = {"name": tool_name, "args": args, "id": "grounding", "type": "tool_call"}
    tool_message = langchain_tool.invoke(tool_call)
    artifact = tool_message.artifact or {}
    if not artifact.get("success", False):
        return []
    return artifact.get("items", [])


LOOKUP_IMPLS: dict[str, Callable[..., list[dict[str, Any]]]] = {
    "find_processes_by_name": lambda args: _call_lookup_tool("find_processes_by_name", args),
    "list_running_processes": lambda args: _call_lookup_tool("list_running_processes", args),
    "search_files": lambda args: _call_lookup_tool("search_files", args),
    "list_files": lambda args: _call_lookup_tool("list_files", args),
    "find_duplicates": lambda args: _call_lookup_tool("find_duplicates", args),
}


def ground_plan(plan: Plan, workspace_root: str) -> dict[int, dict[str, GroundingResult]]:
    """
    For every step in `plan` with grounded (reference) args, executes the
    referenced source step's read-only lookup live and returns the actual
    matches. Returns {step_id: {arg_name: GroundingResult}}.
    """
    steps_by_id: dict[int, PlanStep] = {s.step_id: s for s in plan.steps}
    grounded: dict[int, dict[str, GroundingResult]] = {}

    for step in plan.steps:
        for arg_name, value in step.args.items():
            if not is_reference(value):
                continue

            parsed = parse_reference(value)  # type: ignore[arg-type]
            if parsed is None:
                continue
            source_step_id, field = parsed
            source_step = steps_by_id.get(source_step_id)
            if source_step is None:
                continue

            impl = LOOKUP_IMPLS.get(source_step.tool.value)
            if impl is None:
                continue  # no live implementation registered -- caller should treat as unresolved

            raw_matches = impl(source_step.args)
            logger.debug(
                "Grounding step %d arg '%s' via %s -> found %d match(es)",
                step.step_id, arg_name, source_step.tool.value, len(raw_matches),
            )

            # Attach the specific field being referenced (e.g. "pid") so
            # resolved_value can pull it out directly.
            for m in raw_matches:
                m["_field_value"] = m.get(field)

            grounded.setdefault(step.step_id, {})[arg_name] = GroundingResult(
                arg_name=arg_name,
                source_tool=source_step.tool.value,
                matches=raw_matches,
            )

    return grounded
