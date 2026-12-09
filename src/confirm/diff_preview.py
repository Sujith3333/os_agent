from __future__ import annotations

import logging

from src.planner.schema import Plan
from src.risk.denylist import is_protected_process_name

from .resolvers import GroundingResult

logger = logging.getLogger("confirm.diff_preview")
def _format_arg_value(arg_name: str, value: object, g: GroundingResult | None) -> str:
    if g is None:
        if isinstance(value, list):
            return ", ".join(str(v) for v in value)
        return str(value)
    if not g.exists:
        return "<no match found>"
    if g.ambiguous:
        return f"<ambiguous: {len(g.matches)} matches>"
    match = g.matches[0]
    if arg_name == "pid" and match.get("name"):
        return f"{match['name']} (PID {g.resolved_value})"
    return str(g.resolved_value)
def _format_human_action(step, step_groundings: dict[str, GroundingResult]) -> str:
    def val(key: str, default: str = "") -> str:
        if key not in step.args:
            return default
        return _format_arg_value(key, step.args[key], step_groundings.get(key))
    templates = {
        "delete_file": lambda: f"Delete file: {val('file_name')}",
        "kill_process_by_pid": lambda: f"Terminate process: {val('pid')}",
        "write_file": lambda: f"{'Append to' if step.args.get('append') else 'Write to'} file: {val('path')}",
        "move_file": lambda: f"Move: {val('src')} -> {val('dst')}",
        "copy_file": lambda: f"Copy: {val('src')} -> {val('dst')}",
        "rename_item": lambda: f"Rename: {val('path')} -> {val('new_name')}",
        "unzip_file": lambda: f"Extract archive: {val('zip_path')} -> {val('extract_to', '.')}",
        "zip_files": lambda: f"Compress: {val('paths')} -> {val('output_zip')}",
        "organize_files_by_type": lambda: f"Organize files by type in: {val('path', '.')}",
        "open_application": lambda: f"Open application: {val('app_name')}",
        "launch_application": lambda: f"Launch application: {val('command')}",
        "create_file": lambda: f"Create file: {val('name')} in {val('path', '.')}",
        "create_folder": lambda: f"Create folder: {val('name')} in {val('path', '.')}",
    }
    formatter = templates.get(step.tool.value)
    if formatter:
        return formatter()
    return step.reason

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
            f"  {step.step_id}. {_format_human_action(step, step_groundings)}"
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
