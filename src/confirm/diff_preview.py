"""
Renders the diff/preview a human sees before approving a plan.

Grounded steps show the ACTUAL resolved value (e.g. real process name),
never the raw reference string or a placeholder -- this is what lets the
human catch "that's not the process I meant" instead of blindly approving
a bare PID (Situation 2).
"""

from __future__ import annotations

import logging

from src.planner.schema import Plan
from src.risk.denylist import is_protected_process_name

from .resolvers import GroundingResult

logger = logging.getLogger("confirm.diff_preview")


def render_preview(plan: Plan, groundings: dict[int, dict[str, GroundingResult]]) -> str:
    lines = [f"Your Query: {plan.query}", ""]

    for step in plan.steps:
        step_groundings = groundings.get(step.step_id, {})
        arg_parts = []

        for arg_name, value in step.args.items():
            g = step_groundings.get(arg_name)
            if g is None:
                arg_parts.append(f"{arg_name}={value!r}")
                continue

            if not g.exists:
                arg_parts.append(f"{arg_name}=<NO MATCH from {g.source_tool}>")
            elif g.ambiguous:
                preview_vals = ", ".join(str(m.get("_field_value")) for m in g.matches[:5])
                arg_parts.append(
                    f"{arg_name}=<AMBIGUOUS: {len(g.matches)} matches from "
                    f"{g.source_tool}: {preview_vals}{'...' if len(g.matches) > 5 else ''}>"
                )
            else:
                match = g.matches[0]
                extra = ", ".join(
                    f"{k}={v}" for k, v in match.items() if k != "_field_value"
                )
                arg_parts.append(f"{arg_name}={g.resolved_value} ({extra})")

        logger.info(
            "Step %d (%s) resolved args for confirmation: %s",
            step.step_id,
            step.tool.value,
            ", ".join(arg_parts) if arg_parts else "none",
        )

        lines.append(
            f"  {step.step_id}. {step.reason}"
        )

    return "\n".join(lines)


def has_blocking_grounding_issue(groundings: dict[int, dict[str, GroundingResult]]) -> str | None:
    """
    Returns a reason string if any grounded arg is unresolved (no match),
    ambiguous (multiple matches), or resolves to a protected target -- all
    cases where the plan must NOT be auto-approved. Returns None if
    everything grounded cleanly to a safe target.
    """
    for step_id, args in groundings.items():
        for arg_name, g in args.items():
            if not g.exists:
                return (
                    f"step {step_id}: '{arg_name}' resolved via {g.source_tool} "
                    f"but found no matching target -- refusing rather than guessing"
                )
            if g.ambiguous:
                return (
                    f"step {step_id}: '{arg_name}' resolved via {g.source_tool} "
                    f"to {len(g.matches)} possible matches -- needs a more specific "
                    f"request rather than picking one automatically"
                )

            # Exactly one match -- check it isn't a protected target before
            # letting it anywhere near a human-approve prompt.
            match = g.matches[0]
            proc_name = match.get("name")
            if proc_name and is_protected_process_name(proc_name):
                return (
                    f"step {step_id}: '{arg_name}' resolved to process "
                    f"'{proc_name}' (pid={match.get('pid')}), which is a "
                    f"protected system/runtime process -- refusing regardless "
                    f"of approval"
                )
    return None
