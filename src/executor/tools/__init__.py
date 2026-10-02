from .file_manager_tools import FILE_TOOLS
from .process_manager_tools import PROCESS_MANAGER_TOOLS
from .system_monitor_tools import SYSTEM_MONITOR_TOOLS
from .utility_tools import UTILITY_TOOLS

ALL_TOOLS = FILE_TOOLS + PROCESS_MANAGER_TOOLS + SYSTEM_MONITOR_TOOLS + UTILITY_TOOLS

# Create a mapping of tool name (string) to the LangChain BaseTool object
TOOL_MAP = {tool.name: tool for tool in ALL_TOOLS}

__all__ = [
    "FILE_TOOLS",
    "PROCESS_MANAGER_TOOLS",
    "SYSTEM_MONITOR_TOOLS",
    "UTILITY_TOOLS",
    "ALL_TOOLS",
    "TOOL_MAP",
]
