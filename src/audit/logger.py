from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

from .models import AuditEntry

DEFAULT_LOG_PATH = os.getenv("AUDIT_LOG_PATH", "logs/audit.jsonl")

def append_entry(entry: AuditEntry, log_path: str = DEFAULT_LOG_PATH) -> None:
    path = Path(log_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(entry.model_dump_json())
        f.write("\n")
