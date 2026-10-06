"""
System Monitor tools -- LangChain @tool functions. All read-only.
"""

from __future__ import annotations

import psutil
from langchain_core.tools import tool


@tool(response_format="content_and_artifact")
def get_cpu_usage() -> tuple[str, dict]:
    """Returns CPU percentage, physical core count, and logical processor count."""
    try:
        data = {
            "cpu_percent": psutil.cpu_percent(interval=0.3),
            "physical_cores": psutil.cpu_count(logical=False),
            "logical_cores": psutil.cpu_count(logical=True),
        }
        return f"CPU usage: {data['cpu_percent']}%.", {"success": True, **data}
    except Exception as exc:
        return f"Error getting CPU usage: {exc}", {"success": False, "error": str(exc)}


@tool(response_format="content_and_artifact")
def get_ram_usage() -> tuple[str, dict]:
    """Returns total, used, available RAM (in GB) and percentage utilization."""
    try:
        vm = psutil.virtual_memory()
        gb = 1024**3
        data = {
            "total_gb": round(vm.total / gb, 2),
            "used_gb": round(vm.used / gb, 2),
            "available_gb": round(vm.available / gb, 2),
            "percent_used": vm.percent,
        }
        return f"RAM usage: {data['percent_used']}% ({data['used_gb']}/{data['total_gb']} GB).", {"success": True, **data}
    except Exception as exc:
        return f"Error getting RAM usage: {exc}", {"success": False, "error": str(exc)}


@tool(response_format="content_and_artifact")
def get_disk_usage() -> tuple[str, dict]:
    """Returns disk partition usage statistics (total, used, free spaces)."""
    try:
        gb = 1024**3
        partitions = []
        for part in psutil.disk_partitions(all=False):
            try:
                usage = psutil.disk_usage(part.mountpoint)
            except PermissionError:
                continue
            partitions.append({
                "mountpoint": part.mountpoint,
                "total_gb": round(usage.total / gb, 2),
                "used_gb": round(usage.used / gb, 2),
                "free_gb": round(usage.free / gb, 2),
                "percent_used": usage.percent,
            })
        if not partitions:
            return "No disk partitions found.", {"success": True, "partitions": []}

        part_lines = [
            f"{p['mountpoint']} (Total: {p['total_gb']} GB, Used: {p['used_gb']} GB, Free: {p['free_gb']} GB)"
            for p in partitions
        ]
        msg = "Disk usage: " + "; ".join(part_lines)
        return msg, {"success": True, "partitions": partitions}
    except Exception as exc:
        return f"Error getting disk usage: {exc}", {"success": False, "error": str(exc)}


@tool(response_format="content_and_artifact")
def get_top_resource_processes(metric: str = "cpu", limit: int = 5) -> tuple[str, dict]:
    """Lists the top active processes consuming the most CPU or Memory resources."""
    try:
        key = "cpu_percent" if metric == "cpu" else "memory_percent"
        procs = []
        for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_percent"]):
            try:
                procs.append(p.info)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        procs.sort(key=lambda p: p.get(key) or 0.0, reverse=True)
        top = procs[:limit]
        items = [
            {"pid": p["pid"], "name": p["name"], "value": round(p.get(key) or 0.0, 2)}
            for p in top
        ]
        top_lines = [f"{p['name']} ({p['value']}%)" for p in items]
        msg = f"Top {len(items)} process(es) by {metric}: " + ", ".join(top_lines) if items else "No processes found."
        return msg, {"success": True, "metric": metric, "items": items}
    except Exception as exc:
        return f"Error getting top processes: {exc}", {"success": False, "error": str(exc)}


@tool(response_format="content_and_artifact")
def get_system_health_summary() -> tuple[str, dict]:
    """Provides a combined quick status of CPU, RAM, Disk, and system status."""
    try:
        # NOTE: tool.invoke(dict) with response_format="content_and_artifact"
        # returns ONLY content -- the artifact is only returned when invoked
        # with a full ToolCall. So we call the underlying implementations
        # directly here rather than through .invoke().
        cpu = {
            "cpu_percent": psutil.cpu_percent(interval=0.3),
            "physical_cores": psutil.cpu_count(logical=False),
            "logical_cores": psutil.cpu_count(logical=True),
        }
        vm = psutil.virtual_memory()
        gb = 1024**3
        ram = {
            "total_gb": round(vm.total / gb, 2),
            "used_gb": round(vm.used / gb, 2),
            "available_gb": round(vm.available / gb, 2),
            "percent_used": vm.percent,
        }
        disk_partitions = []
        for part in psutil.disk_partitions(all=False):
            try:
                usage = psutil.disk_usage(part.mountpoint)
            except PermissionError:
                continue
            disk_partitions.append({
                "mountpoint": part.mountpoint,
                "total_gb": round(usage.total / gb, 2),
                "used_gb": round(usage.used / gb, 2),
                "free_gb": round(usage.free / gb, 2),
                "percent_used": usage.percent,
            })
        disk = {"partitions": disk_partitions}

        status = "ok"
        if cpu["cpu_percent"] > 90 or ram["percent_used"] > 90:
            status = "under_pressure"
        disk_str = ", ".join(f"{p['mountpoint']} {p['used_gb']}/{p['total_gb']} GB" for p in disk_partitions)
        msg = f"System status: {status} (CPU {cpu['cpu_percent']}%, RAM {ram['used_gb']}/{ram['total_gb']} GB, Disk: {disk_str})."
        return msg, {"success": True, "cpu": cpu, "ram": ram, "disk": disk, "status": status}
    except Exception as exc:
        return f"Error getting system health summary: {exc}", {"success": False, "error": str(exc)}


SYSTEM_MONITOR_TOOLS = [
    get_cpu_usage,
    get_ram_usage,
    get_disk_usage,
    get_top_resource_processes,
    get_system_health_summary,
]
