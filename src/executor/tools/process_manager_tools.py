"""
Process Manager tools -- LangChain @tool functions.
"""

from __future__ import annotations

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
        return f"{len(items)} process(es) running.", {"success": True, "items": items}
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
        proc_lines = [f"  ⚙️ PID {p['pid']}: {p['name']}" for p in items]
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
def get_process_details(pid: int) -> tuple[str, dict]:
    """Retrieves detailed information (name, status, CPU, RAM, threads, path) for a specific process by PID."""
    try:
        pid = int(pid)
        if not psutil.pid_exists(pid):
            return f"PID {pid} does not exist (may have already exited).", {"success": False, "error": "not_found"}

        proc = psutil.Process(pid)
        with proc.oneshot():
            name = proc.name()
            status = proc.status()
            cpu_percent = proc.cpu_percent(interval=0.1)
            mem_info = proc.memory_info()
            ram_mb = round(mem_info.rss / (1024 * 1024), 2)
            num_threads = proc.num_threads()
            try:
                exe_path = proc.exe()
            except (psutil.AccessDenied, psutil.NoSuchProcess):
                exe_path = "N/A"

        details = {
            "pid": pid,
            "name": name,
            "status": status,
            "cpu_percent": cpu_percent,
            "ram_mb": ram_mb,
            "num_threads": num_threads,
            "exe": exe_path,
        }

        msg = (
            f"Process Details (PID {pid}):\n"
            f"  • Name: {name}\n"
            f"  • Status: {status}\n"
            f"  • Memory (RAM): {ram_mb} MB\n"
            f"  • Threads: {num_threads}\n"
            f"  • Path: {exe_path}"
        )
        return msg, {"success": True, "details": details}
    except Exception as exc:
        return f"Error retrieving process details: {exc}", {"success": False, "error": str(exc)}


PROCESS_MANAGER_TOOLS = [
    list_running_processes,
    find_processes_by_name,
    launch_application,
    kill_process_by_pid,
    get_process_details,
]
