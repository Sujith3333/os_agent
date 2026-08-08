import logging
from typing import Any, Dict
from src.executor.tools import TOOL_MAP

logger = logging.getLogger("executor")


def execute_step(tool_name: str, args: Dict[str, Any]) -> Any:
    """
    Look up the tool by name in the TOOL_MAP and invoke it with the provided arguments.
    Returns the tool's return value, or an error string if execution fails.
    """
    if tool_name not in TOOL_MAP:
        error_msg = f"Tool '{tool_name}' is not registered or approved."
        logger.error(error_msg)
        return f"Execution error: {error_msg}"

    tool = TOOL_MAP[tool_name]
    logger.info("Executing tool %s with arguments: %s", tool_name, args)

    try:
        # LangChain BaseTool.invoke accepts the arguments dictionary
        result = tool.invoke(args)
        logger.info("Tool %s executed successfully. Result snippet: %s", tool_name, str(result)[:200])
        return result
    except Exception as exc:
        error_msg = f"Error executing tool {tool_name}: {exc}"
        logger.exception(error_msg)
        return f"Execution error: {error_msg}"
