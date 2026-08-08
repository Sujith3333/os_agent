import subprocess
from typing import Any

import psutil
from langchain_core.tools import tool


APP_COMMANDS = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
}

PROTECTED_PROCESS_NAMES = {
    "csrss.exe",
    "dwm.exe",
    "lsass.exe",
    "services.exe",
    "smss.exe",
    "svchost.exe",
    "system",
    "wininit.exe",
    "winlogon.exe",
}


@tool
def list_running_processes(limit: int = 20) -> list[dict[str, Any]] | str:
    """
    List running processes with PID, name, CPU percent, and memory usage.
    """
    try:
        processes = []
        for process in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
            info = process.info
            memory_info = info.get("memory_info")
            processes.append(
                {
                    "pid": info.get("pid"),
                    "name": info.get("name") or "unknown",
                    "cpu_percent": info.get("cpu_percent") or 0.0,
                    "memory_mb": round((memory_info.rss if memory_info else 0) / (1024**2), 2),
                }
            )

        return sorted(processes, key=lambda item: item["memory_mb"], reverse=True)[:limit]
    except Exception as exc:
        return f"Error listing processes: {exc}"


@tool
def find_processes_by_name(name: str) -> list[dict[str, Any]] | str:
    """
    Find running processes by partial process name.
    """
    try:
        query = name.strip().lower()
        matches = []
        for process in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
            process_name = process.info.get("name") or ""
            if query not in process_name.lower():
                continue

            memory_info = process.info.get("memory_info")
            matches.append(
                {
                    "pid": process.info.get("pid"),
                    "name": process_name,
                    "cpu_percent": process.info.get("cpu_percent") or 0.0,
                    "memory_mb": round((memory_info.rss if memory_info else 0) / (1024**2), 2),
                }
            )

        if not matches:
            return f"No running process found matching '{name}'."
        return matches
    except Exception as exc:
        return f"Error finding processes: {exc}"


@tool
def launch_application(app_name: str) -> str:
    """
    Launch an approved Windows application by name: notepad, calculator, calc, paint, explorer.
    """
    app_key = app_name.strip().lower()
    if app_key not in APP_COMMANDS:
        allowed = ", ".join(sorted(APP_COMMANDS))
        return f"Application '{app_name}' is not approved. Approved apps: {allowed}."

    try:
        subprocess.Popen(APP_COMMANDS[app_key])
        return f"Application '{app_name}' launched successfully."
    except Exception as exc:
        return f"Error launching application: {exc}"


@tool
def kill_process_by_pid(pid: int) -> str:
    """
    Terminate a process by PID when it is not system-critical.
    """
    try:
        process = psutil.Process(pid)
        process_name = process.name()

        if process_name.lower() in PROTECTED_PROCESS_NAMES:
            return f"Refused to kill protected process '{process_name}' with PID {pid}."

        process.terminate()
        try:
            process.wait(timeout=5)
            return f"Process '{process_name}' with PID {pid} terminated successfully."
        except psutil.TimeoutExpired:
            return f"Process '{process_name}' with PID {pid} did not terminate within 5 seconds."
    except psutil.NoSuchProcess:
        return f"No process found with PID {pid}."
    except Exception as exc:
        return f"Error terminating process: {exc}"


PROCESS_MANAGER_TOOLS = [
    list_running_processes,
    find_processes_by_name,
    launch_application,
    kill_process_by_pid,
]
