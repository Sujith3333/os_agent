from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

from src.risk import resolve_workspace_path

def get_workspace_root() -> str:
    return os.getenv("AGENT_WORKSPACE_ROOT", os.path.join(os.getcwd(), "workspace"))

def workspace_path(rel_path: str) -> Path:
    """Resolves + guards a workspace-relative path. Raises PathTraversalError
    (from risk.path_guard) if it escapes the workspace or hits the denylist."""
    return resolve_workspace_path(get_workspace_root(), rel_path)
