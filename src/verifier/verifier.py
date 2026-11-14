from __future__ import annotations

import logging
from pathlib import Path

import psutil

logger = logging.getLogger("verifier")

MAX_ATTEMPTS = 2

_FILE_EXISTS_TOOLS = {
    "create_file",
    "write_file",
    "move_file",
    "rename_item",
    "copy_file",
    "zip_files",
}
_DIR_EXISTS_TOOLS = {
    "create_folder",
    "unzip_file",
}
_STATEFUL_TOOLS = _FILE_EXISTS_TOOLS | _DIR_EXISTS_TOOLS | {"delete_file", "kill_process_by_pid"}

def verify_step(tool: str, result: dict, workspace_root: str) -> bool:
    """
    Common verification function for all tools with real-world side effects.
    Independently confirms the expected outcome occurred on disk or in the process table.
    """
    root = Path(workspace_root).resolve()
    output = result.get("output", {})

    if tool == "kill_process_by_pid":
        pid = output.get("killed_pid")
        return pid is not None and not psutil.pid_exists(int(pid))

    if tool == "delete_file":
        file_name = result.get("resolved_args", {}).get("file_name", "")
        return not (root / file_name).exists()

    if tool in _DIR_EXISTS_TOOLS:
        rel_dir = output.get("dest") or output.get("path", "")
        return (root / rel_dir).is_dir()

    if tool in _FILE_EXISTS_TOOLS:
        rel_path = output.get("path", "")
        return (root / rel_path).exists()

    return True

def verify_results(results: list[dict], workspace_root: str) -> list[dict]:
    """
    Mutates and returns `results` with `verified` set per step. Steps that
    the Executor already marked "failed" or "skipped" are left verified=False.
    """
    for result in results:
        if result["status"] != "success":
            result["verified"] = False
            continue

        tool_name = result["tool"]
        if tool_name not in _STATEFUL_TOOLS:
            result["verified"] = True
            continue

        try:
            result["verified"] = verify_step(tool_name, result, workspace_root)
        except Exception as exc:  # noqa: BLE001
            result["verified"] = False
            result["error"] = f"verification raised {type(exc).__name__}: {exc}"

        if not result["verified"] and not result["error"]:
            result["error"] = "post-execution check found the expected outcome did not occur"

        if result["verified"]:
            logger.info("Step %d (%s) independently verified", result["step_id"], tool_name)
        else:
            logger.warning("Step %d (%s) verification failed: %s", result["step_id"], tool_name, result["error"])

    return results

def steps_needing_retry(results: list[dict]) -> list[int]:
    """Step IDs that failed/weren't verified and still have retry budget."""
    return [
        r["step_id"] for r in results
        if r["status"] != "success" or not r["verified"]
        if r["attempts"] < MAX_ATTEMPTS
        if r["status"] != "skipped"
    ]

def steps_needing_escalation(results: list[dict]) -> list[int]:
    """Step IDs that failed/weren't verified and have exhausted retries."""
    return [
        r["step_id"] for r in results
        if (r["status"] != "success" or not r["verified"])
        if r["attempts"] >= MAX_ATTEMPTS or r["status"] == "skipped"
    ]
