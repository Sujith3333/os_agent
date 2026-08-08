import platform
from datetime import datetime
from typing import Any

import psutil
from langchain_core.tools import tool


def _bytes_to_gb(value: int | float) -> float:
    return round(value / (1024**3), 2)


@tool
def get_cpu_usage(interval_seconds: float = 1.0) -> dict[str, Any] | str:
    """
    Return current CPU usage details.
    """
    try:
        return {
            "cpu_percent": psutil.cpu_percent(interval=interval_seconds),
            "cpu_count_logical": psutil.cpu_count(logical=True),
            "cpu_count_physical": psutil.cpu_count(logical=False),
        }
    except Exception as exc:
        return f"Error reading CPU usage: {exc}"


@tool
def get_ram_usage() -> dict[str, Any] | str:
    """
    Return current RAM usage details.
    """
    try:
        memory = psutil.virtual_memory()
        return {
            "total_gb": _bytes_to_gb(memory.total),
            "available_gb": _bytes_to_gb(memory.available),
            "used_gb": _bytes_to_gb(memory.used),
            "used_percent": memory.percent,
        }
    except Exception as exc:
        return f"Error reading RAM usage: {exc}"


@tool
def get_disk_usage(path: str = ".") -> dict[str, Any] | str:
    """
    Return disk usage details for a path.
    """
    try:
        disk = psutil.disk_usage(path)
        return {
            "path": path,
            "total_gb": _bytes_to_gb(disk.total),
            "used_gb": _bytes_to_gb(disk.used),
            "free_gb": _bytes_to_gb(disk.free),
            "used_percent": disk.percent,
        }
    except Exception as exc:
        return f"Error reading disk usage: {exc}"


@tool
def get_top_resource_processes(limit: int = 5) -> list[dict[str, Any]] | str:
    """
    Return the top running processes by memory usage.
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
        return f"Error reading process usage: {exc}"


@tool
def get_system_health_summary() -> dict[str, Any] | str:
    """
    Return a read-only summary of CPU, RAM, disk, and OS health.
    """
    try:
        cpu_percent = psutil.cpu_percent(interval=1)
        memory = psutil.virtual_memory()
        disk = psutil.disk_usage(".")

        warnings = []
        if cpu_percent >= 85:
            warnings.append("CPU usage is high.")
        if memory.percent >= 85:
            warnings.append("RAM usage is high.")
        if disk.percent >= 85:
            warnings.append("Disk usage is high.")

        status = "warning" if warnings else "healthy"
        return {
            "status": status,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "os": platform.platform(),
            "cpu_percent": cpu_percent,
            "ram_used_percent": memory.percent,
            "disk_used_percent": disk.percent,
            "warnings": warnings,
        }
    except Exception as exc:
        return f"Error building health summary: {exc}"


SYSTEM_MONITOR_TOOLS = [
    get_cpu_usage,
    get_ram_usage,
    get_disk_usage,
    get_top_resource_processes,
    get_system_health_summary,
]
