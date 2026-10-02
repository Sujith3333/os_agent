"""
Path resolution and traversal protection.

Every literal (non-referenced) path argument the Planner emits gets run
through here before it's allowed into a risk-tier decision. This is what
actually stops "../../etc/passwd" or a symlink pointing outside the
workspace, regardless of what the Planner or Risk Classifier "intended".
"""

from __future__ import annotations

from pathlib import Path

from .denylist import is_protected_path


class PathTraversalError(Exception):
    """Raised when a path resolves outside the workspace root, or matches
    a protected pattern."""


def resolve_workspace_path(workspace_root: str, rel_path: str) -> Path:
    """
    Resolves `rel_path` (as emitted by the Planner, workspace-relative)
    against `workspace_root`, following symlinks, and verifies the result
    is still inside the workspace. Raises PathTraversalError otherwise.
    """
    root = Path(workspace_root).resolve()
    candidate = (root / rel_path).resolve()

    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise PathTraversalError(
            f"'{rel_path}' resolves to {candidate}, which is outside the "
            f"workspace root {root}"
        ) from exc

    if is_protected_path(rel_path):
        raise PathTraversalError(f"'{rel_path}' matches a protected path pattern")

    return candidate
