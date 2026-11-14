from __future__ import annotations

from typing import Any
from langchain_core.tools import tool

@tool(response_format="content_and_artifact")
def calculate(operation: str, values: Any) -> tuple[str, dict]:
    """Performs mathematical and resource calculations for OS and system data.
    Supported operations:
      - 'add' (or 'sum'): Sum of all numbers (e.g., total RAM or file sizes).
      - 'subtract': values[0] minus sum of remaining values (e.g., remaining capacity).
      - 'multiply': Product of all numbers.
      - 'divide': values[0] / values[1].
      - 'average': Mean of all numbers (e.g., average CPU usage across processes).
      - 'percentage': values[0] as a percentage of values[1] (e.g., process RAM vs total RAM).
      - 'max': Highest value in list (e.g., peak resource consumer).
      - 'min': Lowest value in list.
      - 'bytes_to_mb': Converts bytes (values[0]) to Megabytes (MB).
      - 'bytes_to_gb': Converts bytes (values[0]) to Gigabytes (GB).
      - 'mb_to_gb': Converts Megabytes (values[0]) to Gigabytes (GB).
    """
    try:
        if not isinstance(values, (list, tuple)):
            values = [values]

        try:
            flat_values: list[float] = []
            for item in values:
                if isinstance(item, (list, tuple)):
                    flat_values.extend([float(x) for x in item])
                else:
                    flat_values.append(float(item))
            values = flat_values
        except (ValueError, TypeError) as exc:
            return f"Error: all elements in 'values' must be numbers. {exc}", {"success": False, "error": "invalid_values"}

        if not values:
            return "Error: 'values' list cannot be empty.", {"success": False, "error": "empty_values"}

        op = operation.lower().strip()
        unit = ""

        if op in ("add", "sum"):
            result = sum(values)
        elif op == "subtract":
            result = values[0] - sum(values[1:])
        elif op == "multiply":
            result = 1.0
            for v in values:
                result *= v
        elif op == "divide":
            if len(values) < 2:
                return "Error: 'divide' requires at least 2 values.", {"success": False, "error": "insufficient_values"}
            if values[1] == 0:
                return "Error: Division by zero.", {"success": False, "error": "division_by_zero"}
            result = values[0] / values[1]
        elif op == "average":
            result = sum(values) / len(values)
        elif op == "percentage":
            if len(values) < 2:
                return "Error: 'percentage' requires at least 2 values (part, total).", {"success": False, "error": "insufficient_values"}
            if values[1] == 0:
                return "Error: Division by zero.", {"success": False, "error": "division_by_zero"}
            result = round((values[0] / values[1]) * 100, 2)
            unit = "%"
        elif op == "max":
            result = max(values)
        elif op == "min":
            result = min(values)
        elif op == "bytes_to_mb":
            mb = round(values[0] / (1024 ** 2), 2)
            if mb >= 1024:
                result = round(values[0] / (1024 ** 3), 2)
                unit = "GB"
            else:
                result = mb
                unit = "MB"
        elif op == "bytes_to_gb":
            gb = round(values[0] / (1024 ** 3), 2)
            if 0 < gb < 1.0:
                result = round(values[0] / (1024 ** 2), 2)
                unit = "MB"
            else:
                result = gb
                unit = "GB"
        elif op == "mb_to_gb":
            result = round(values[0] / 1024, 2)
            unit = "GB"
        else:
            supported = "add, subtract, multiply, divide, average, percentage, max, min, bytes_to_mb, bytes_to_gb, mb_to_gb"
            return f"Unknown operation '{operation}'. Supported operations: {supported}.", {
                "success": False,
                "error": "unknown_operation",
            }

        if isinstance(result, float) and result.is_integer():
            result = int(result)
        elif isinstance(result, float):
            result = round(result, 4)

        display = f"Result: {result} {unit}".strip() if unit else f"Result: {result}"
        return display, {"success": True, "result": result, "operation": op, "unit": unit}
    except Exception as exc:
        return f"Error calculating: {exc}", {"success": False, "error": str(exc)}

UTILITY_TOOLS = [calculate]
