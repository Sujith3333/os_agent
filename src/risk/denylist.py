"""
Deny-lists for the Risk Classifier.

Plain data + plain functions -- no LLM involvement, no heuristics. These
are hard boundaries: anything matching here is refused outright, it is
never merely routed to human_confirm, because no amount of human approval
should make it acceptable to touch these targets from this agent.
"""

from __future__ import annotations

import re

# Workspace-relative path fragments that are always off-limits, even if the
# resolved path is technically inside the workspace root.
PROTECTED_PATH_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(^|/)\.ssh(/|$)"),
    re.compile(r"(^|/)\.env(\.|$)"),
    re.compile(r"(^|/)\.git(/|$)"),
    re.compile(r"(^|/)id_rsa"),
    re.compile(r"(^|/)credentials"),
    re.compile(r"(^|/)secrets?(/|$)", re.IGNORECASE),
]

# Process names that must never be killed by this agent, full stop --
# these are OS-critical or would take down the agent's own host process.
PROTECTED_PROCESS_NAMES: set[str] = {
    "systemd", "init", "kernel_task", "launchd",
    "explorer.exe", "csrss.exe", "wininit.exe", "winlogon.exe",
    "python", "python3",  # don't let the agent kill its own runtime
}


def is_protected_path(rel_path: str) -> bool:
    """Checks a workspace-relative path string against the deny patterns."""
    normalized = rel_path.replace("\\", "/")
    return any(p.search(normalized) for p in PROTECTED_PATH_PATTERNS)


def is_protected_process_name(name: str) -> bool:
    return name.strip().lower() in {n.lower() for n in PROTECTED_PROCESS_NAMES}
