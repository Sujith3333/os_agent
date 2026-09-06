"""
Shared workspace-path helper for LangChain @tool functions.

LangChain tool signatures only accept args the Planner/LLM would actually
supply (file_name, path, pid, ...) -- workspace_root is an execution-
environment concern, not something the Planner should ever be asked to
pass. So it's read from env here, same convention as graph/nodes.py's
WORKSPACE_ROOT, rather than threaded through every tool's signature.
"""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv()

from src.risk import resolve_workspace_path


def get_workspace_root() -> str:
    return os.getenv("AGENT_WORKSPACE_ROOT", os.path.join(os.getcwd(), "workspace"))


def workspace_path(rel_path: str) -> Path:
    """Resolves + guards a workspace-relative path. Raises PathTraversalError
    (from risk.path_guard) if it escapes the workspace or hits the denylist."""
    return resolve_workspace_path(get_workspace_root(), rel_path)
