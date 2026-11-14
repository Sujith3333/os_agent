from __future__ import annotations

import re

PROTECTED_PATH_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"(^|/)\.ssh(/|$)"),
    re.compile(r"(^|/)\.env(\.|$)"),
    re.compile(r"(^|/)\.git(/|$)"),
    re.compile(r"(^|/)id_rsa"),
    re.compile(r"(^|/)credentials"),
    re.compile(r"(^|/)secrets?(/|$)", re.IGNORECASE),
]

PROTECTED_PROCESS_NAMES: set[str] = {
    "systemd", "init", "kernel_task", "launchd",
    "explorer.exe", "csrss.exe", "wininit.exe", "winlogon.exe",
    "python", "python3",
}

def is_protected_path(rel_path: str) -> bool:
    """Checks a workspace-relative path string against the deny patterns."""
    normalized = rel_path.replace("\\", "/")
    return any(p.search(normalized) for p in PROTECTED_PATH_PATTERNS)

def is_protected_process_name(name: str) -> bool:
    return name.strip().lower() in {n.lower() for n in PROTECTED_PROCESS_NAMES}
