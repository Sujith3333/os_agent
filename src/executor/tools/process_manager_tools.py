"""
Process Manager tools -- LangChain @tool functions.
"""

from __future__ import annotations

from collections import Counter
import subprocess

import psutil
from langchain_core.tools import tool

_ALLOWED_LAUNCH_COMMANDS: dict[str, list[str]] = {
    "notepad": ["notepad.exe"],
    "calc": ["calc.exe"],
}


@tool(response_format="content_and_artifact")
def list_running_processes() -> tuple[str, dict]:
    """Lists active running processes with PID, Name, CPU, and RAM usage."""
    try:
        items = []
        for proc in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
            try:
                items.append({
                    "pid": proc.info["pid"],
                    "name": proc.info["name"],
                    "cpu_percent": proc.info.get("cpu_percent"),
                    "ram_percent": round(proc.info.get("memory_percent") or 0.0, 2),
                })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        if not items:
            return "No running processes found.", {"success": True, "items": []}

        counts = Counter(p["name"] for p in items if p.get("name"))
        proc_lines = [
            f"  • {name} ({count} instances)" if count > 1 else f"  • {name}"
            for name, count in sorted(counts.items())
        ]
        msg = f"Running processes ({len(counts)} unique, {len(items)} total):\n" + "\n".join(proc_lines)
        return msg, {"success": True, "items": items}
    except Exception as exc:
        return f"Error listing processes: {exc}", {"success": False, "error": str(exc)}


@tool(response_format="content_and_artifact")
def find_processes_by_name(name: str) -> tuple[str, dict]:
    """Filters and finds active processes by name."""
    try:
        target = name.lower()
        items = []
        for proc in psutil.process_iter(["pid", "name"]):
            try:
                if target in (proc.info.get("name") or "").lower():
                    items.append({"pid": proc.info["pid"], "name": proc.info["name"]})
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        if not items:
            return f"No running processes found matching '{name}'.", {"success": True, "items": []}
        proc_lines = [f"PID {p['pid']}: {p['name']}" for p in items]
        msg = f"Found {len(items)} process(es) matching '{name}':\n" + "\n".join(proc_lines)
        return msg, {"success": True, "items": items}
    except Exception as exc:
        return f"Error finding processes: {exc}", {"success": False, "error": str(exc)}


@tool(response_format="content_and_artifact")
def launch_application(command: str) -> tuple[str, dict]:
    """Launches a background process/executable using system command lines."""
    try:
        key = command.lower()
        if key not in _ALLOWED_LAUNCH_COMMANDS:
            raise ValueError(f"'{command}' is not a whitelisted launch command")
        proc = subprocess.Popen(_ALLOWED_LAUNCH_COMMANDS[key])  # noqa: S603
        return f"Launched '{command}' (pid={proc.pid}).", {"success": True, "launched": key, "pid": proc.pid}
    except Exception as exc:
        return f"Error launching application: {exc}", {"success": False, "error": str(exc)}


@tool(response_format="content_and_artifact")
def kill_process_by_pid(pid: int) -> tuple[str, dict]:
    """Terminates a specific running process using its Process ID (PID)."""
    try:
        pid = int(pid)
        if not psutil.pid_exists(pid):
            return f"PID {pid} does not exist (may have already exited).", {
                "success": False, "error": "not_found",
            }
        proc = psutil.Process(pid)
        name = proc.name()
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except psutil.TimeoutExpired:
            proc.kill()
        return f"Process {pid} ('{name}') terminated.", {"success": True, "killed_pid": pid, "name": name}
    except Exception as exc:
        return f"Error killing process: {exc}", {"success": False, "error": str(exc)}


@tool(response_format="content_and_artifact")
def get_process_details(pid: int | list[int], name: str = "") -> tuple[str, dict]:
    """Retrieves detailed information (name, status, CPU, RAM, threads, path) for a single process PID or a list of PIDs."""
    try:
        pids = [int(p) for p in pid] if isinstance(pid, list) else [int(pid)]
        if not pids:
            target_str = f" for '{name}'" if name else ""
            return f"No active processes found{target_str} (0 bytes RAM).", {
                "success": True,
                "items": [],
            }

        items = []

        for p_id in pids:
            if not psutil.pid_exists(p_id):
                continue
            try:
                proc = psutil.Process(p_id)
                with proc.oneshot():
                    proc_name = proc.name()
                    status = proc.status()
                    cpu_percent = proc.cpu_percent(interval=0.0)
                    mem_info = proc.memory_info()
                    ram_bytes = mem_info.rss
                    num_threads = proc.num_threads()
                    try:
                        exe_path = proc.exe()
                    except (psutil.AccessDenied, psutil.NoSuchProcess):
                        exe_path = "N/A"

                details = {
                    "pid": p_id,
                    "name": proc_name,
                    "status": status,
                    "cpu_percent": cpu_percent,
                    "ram_bytes": ram_bytes,
                    "num_threads": num_threads,
                    "exe": exe_path,
                }
                items.append(details)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue

        if not items:
            target_str = f" for '{name}'" if name else ""
            if len(pids) == 1:
                return f"PID {pids[0]}{target_str} does not exist (may have already exited).", {"success": False, "error": "not_found"}
            return f"None of the provided PIDs ({pids}){target_str} are active.", {"success": False, "error": "not_found"}

        total_bytes = sum(item["ram_bytes"] for item in items)

        if not name and items:
            name = items[0]["name"]

        if len(pids) == 1:
            p = items[0]
            msg = (
                f"Process Details (PID {p['pid']}):\n"
                f"  • Name: {p['name']}\n"
                f"  • Status: {p['status']}\n"
                f"  • Memory (RAM): {p['ram_bytes']} bytes\n"
                f"  • Threads: {p['num_threads']}\n"
                f"  • Path: {p['exe']}"
            )
        else:
            proc_lines = [
                f"  • PID {item['pid']} ({item['name']}): {item['ram_bytes']} bytes RAM"
                for item in items
            ]
            label = f" for '{name}'" if name else ""
            msg = (
                f"Retrieved details for {len(items)} process(es){label} (Total RAM: {total_bytes} bytes):\n"
                + "\n".join(proc_lines)
            )

        return msg, {
            "success": True,
            "items": items,
        }
    except Exception as exc:
        return f"Error retrieving process details: {exc}", {"success": False, "error": str(exc)}


PROCESS_MANAGER_TOOLS = [
    list_running_processes,
    find_processes_by_name,
    launch_application,
    kill_process_by_pid,
    get_process_details,
]
