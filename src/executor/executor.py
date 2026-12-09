from __future__ import annotations

import logging
from typing import Any

import psutil

from src.planner.schema import Plan, PlanStep
from src.graph.state import StepResult
from src.planner.tool_registry import is_reference, parse_reference
from src.risk.denylist import is_protected_path, is_protected_process_name
from src.risk.path_guard import PathTraversalError, resolve_workspace_path
from src.risk.classifier import TOOL_RISK_TIERS

from .tools import TOOL_MAP

logger = logging.getLogger("executor")

def _invoke_tool(tool_name: str, resolved_args: dict, step_id: int) -> tuple[str, dict]:
    """
    Invokes a LangChain tool via the ToolCall interface to get back both
    content (string) and artifact (structured dict). Raises on missing
    tool or on artifact["success"] is False, so callers can rely on a
    single try/except for failure detection regardless of whether the
    tool raised an exception or caught its own and returned success=False.
    """
    langchain_tool = TOOL_MAP.get(tool_name)
    if langchain_tool is None:
        raise ValueError(f"no tool registered for '{tool_name}'")

    tool_call = {
        "name": tool_name,
        "args": resolved_args,
        "id": f"step_{step_id}",
        "type": "tool_call",
    }
    tool_message = langchain_tool.invoke(tool_call)
    content = tool_message.content
    artifact = tool_message.artifact or {"success": False, "error": "tool returned no artifact"}

    if not artifact.get("success", False):
        raise RuntimeError(artifact.get("error") or content)

    return content, artifact

class ReferenceResolutionError(Exception):
    """A $step_N reference couldn't be resolved (missing, empty, or ambiguous)."""

class GuardViolationError(Exception):
    """Last-mile safety check failed immediately before execution."""

def _extract_field(output: dict, field: str) -> object:
    """
    Pulls `field` out of a prior step's output. Handles both direct fields
    (e.g. get_cpu_usage's {"cpu_percent": ...}) and list-shaped lookup
    results (e.g. find_processes_by_name's {"items": [{"pid": ...}]}),
    where exactly one item is required to resolve unambiguously.
    """
    if field in output:
        return output[field]

    for list_key in ("items", "matches", "processes", "partitions"):
        items = output.get(list_key)
        if isinstance(items, list):
            if len(items) == 0:
                return []
            if len(items) == 1:
                if field not in items[0]:
                    raise ReferenceResolutionError(
                        f"field '{field}' not present in referenced step's result"
                    )
                return items[0][field]

            results = [item[field] for item in items if isinstance(item, dict) and field in item]
            if not results:
                raise ReferenceResolutionError(
                    f"field '{field}' not present in referenced step's items"
                )
            return results

    for val in output.values():
        if isinstance(val, dict) and field in val:
            return val[field]

    raise ReferenceResolutionError(f"field '{field}' not found in referenced step's output")

def _resolve_single_value(val: Any, executed_outputs: dict[int, dict], key_context: str) -> Any:
    if is_reference(val):
        parsed = parse_reference(val)  # type: ignore[arg-type]
        if parsed is not None:
            source_step_id, field = parsed
            if source_step_id not in executed_outputs:
                raise ReferenceResolutionError(
                    f"'{key_context}' references step {source_step_id}, which hasn't executed yet"
                )
            return _extract_field(executed_outputs[source_step_id], field)
        return val

    if isinstance(val, list):
        return [_resolve_single_value(item, executed_outputs, key_context) for item in val]

    if isinstance(val, dict):
        return {k: _resolve_single_value(v, executed_outputs, f"{key_context}.{k}") for k, v in val.items()}

    return val

def resolve_step_args(step: PlanStep, executed_outputs: dict[int, dict]) -> dict:
    """Substitutes $step_N.output.field references with real values from
    steps that have already executed in THIS run (handles scalars, lists, and dicts)."""
    resolved = {}
    for key, value in step.args.items():
        resolved[key] = _resolve_single_value(value, executed_outputs, key)

    return resolved

def _pre_execution_guard(tool_name: str, resolved_args: dict, workspace_root: str) -> None:
    """Last-mile check, run immediately before dispatch for anything
    touching a path or a process, regardless of what already passed
    Risk Classifier / Human Confirm."""
    PATH_ARG_KEYS = (
        "path", "src", "dst", "file_name", "paths",
        "output_zip", "zip_path", "extract_to", "path1", "path2",
    )
    for key in PATH_ARG_KEYS:
        if key not in resolved_args:
            continue
        raw_val = resolved_args[key]
        vals = raw_val if isinstance(raw_val, list) else [raw_val]
        for v in vals:
            value = str(v)
            try:
                resolve_workspace_path(workspace_root, value)
            except PathTraversalError as exc:
                raise GuardViolationError(str(exc)) from exc

    ENTRY_NAME_KEYS = {
        "create_folder": "name",
        "create_file": "name",
        "rename_item": "new_name",
    }
    name_key = ENTRY_NAME_KEYS.get(tool_name)
    if name_key and name_key in resolved_args:
        entry_name = str(resolved_args[name_key])
        if "/" in entry_name or "\\" in entry_name or entry_name in ("", ".", "..") or is_protected_path(entry_name):
            raise GuardViolationError(
                f"invalid or protected entry name '{entry_name}' for {tool_name}"
            )
    if tool_name == "kill_process_by_pid":
        raw_pid = resolved_args.get("pid")
        if isinstance(raw_pid, list):
            raise GuardViolationError(f"kill_process_by_pid requires a single scalar pid, got {raw_pid!r}")
        try:
            pid = int(raw_pid)
        except (TypeError, ValueError) as exc:
            raise GuardViolationError(f"invalid pid {raw_pid!r}") from exc
        if psutil.pid_exists(pid):
            name = psutil.Process(pid).name()
            if is_protected_process_name(name):
                raise GuardViolationError(
                    f"pid {pid} is process '{name}', which is protected"
                )

def execute_step(step: PlanStep, executed_outputs: dict[int, dict], workspace_root: str) -> dict:
    """
    Executes a single step. Returns a result dict (see StepResult shape in
    graph/state.py) -- never raises; failures are captured as status="failed".
    """
    result = StepResult(
        step_id=step.step_id,
        tool=step.tool.value,
        args=step.args,
        resolved_args={},
        status="failed",
        verified=False,
        attempts=1,
        error=None,
        output={},
        message=None,
    )

    try:
        resolved_args = resolve_step_args(step, executed_outputs)
        result.resolved_args = resolved_args
        logger.info("Executing step %d: tool='%s', args=%s", step.step_id, step.tool.value, resolved_args)

        _pre_execution_guard(step.tool.value, resolved_args, workspace_root)

        content, artifact = _invoke_tool(step.tool.value, resolved_args, step.step_id)
        result.output = artifact
        result.message = content
        result.status = "success"
        logger.info("Step %d (%s) executed successfully", step.step_id, step.tool.value)

    except Exception as exc:  # noqa: BLE001
        result.error = f"{type(exc).__name__}: {exc}"
        logger.warning("Step %d (%s) failed: %s", step.step_id, step.tool.value, result.error)

    return result.model_dump()

def _find_referenced_steps(val: Any) -> set[int]:
    """Recursively finds all step IDs referenced in an argument value or structure."""
    referenced: set[int] = set()
    if is_reference(val):
        parsed = parse_reference(val)  # type: ignore[arg-type]
        if parsed is not None:
            referenced.add(parsed[0])
    elif isinstance(val, list):
        for item in val:
            referenced.update(_find_referenced_steps(item))
    elif isinstance(val, dict):
        for v in val.values():
            referenced.update(_find_referenced_steps(v))
    return referenced

def run_plan(plan: Plan, workspace_root: str) -> list[dict]:
    """
    Executes steps in plan order with dependency-aware fault tolerance:
    - If a step fails, its failure is recorded.
    - If a subsequent step depends on output from a failed step, it is marked
      failed with an error explaining the dependency failure.
    - Subsequent independent steps continue executing.
    - If a high-risk step fails, execution aborts and all subsequent steps
      are skipped.
    """
    logger.info("Starting execution of %d plan step(s)", len(plan.steps))
    executed_outputs: dict[int, dict] = {}
    failed_step_ids: set[int] = set()
    results: list[dict] = []
    aborted = False

    for step in plan.steps:
        is_high_risk = TOOL_RISK_TIERS.get(step.tool.value, "low") == "high"

        if aborted:
            skipped_result = StepResult(
                step_id=step.step_id,
                tool=step.tool.value,
                args=step.args,
                resolved_args={},
                status="skipped",
                verified=False,
                attempts=0,
                error="skipped after execution was aborted",
                output={},
                message=None,
            )
            results.append(skipped_result.model_dump())
            continue

        referenced_steps = _find_referenced_steps(step.args)
        failed_deps = referenced_steps.intersection(failed_step_ids)
        if failed_deps:
            failed_deps_str = ", ".join(f"step_{s_id}" for s_id in sorted(failed_deps))
            err_msg = f"Cannot execute: depends on output from failed step(s) [{failed_deps_str}]"
            dep_failed_result = StepResult(
                step_id=step.step_id,
                tool=step.tool.value,
                args=step.args,
                resolved_args={},
                status="failed",
                verified=False,
                attempts=2,
                error=err_msg,
                output={},
                message=None,
            )
            results.append(dep_failed_result.model_dump())
            failed_step_ids.add(step.step_id)
            logger.warning("Step %d (%s) failed due to dependency: %s", step.step_id, step.tool.value, err_msg)
            if is_high_risk:
                aborted = True
                logger.warning("High-risk step %d (%s) failed; aborting subsequent steps", step.step_id, step.tool.value)
            continue

        result = execute_step(step, executed_outputs, workspace_root)
        results.append(result)

        if result["status"] == "success":
            executed_outputs[step.step_id] = result["output"]
        else:
            failed_step_ids.add(step.step_id)
            if is_high_risk:
                aborted = True
                logger.warning(
                    "High-risk step %d (%s) failed; execution aborted and subsequent steps will be skipped",
                    step.step_id,
                    step.tool.value,
                )
            else:
                logger.warning(
                    "Step %d (%s) failed; continuing with remaining independent steps",
                    step.step_id,
                    step.tool.value,
                )

    return results
