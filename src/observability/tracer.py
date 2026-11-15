from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger("observability.tracer")

def is_langfuse_enabled() -> bool:
    """Checks whether valid Langfuse credentials are configured in the environment."""
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY")
    return bool(public_key and secret_key and not public_key.startswith("your_"))

def get_langfuse_callback() -> Any | None:
    """
    Instantiates and returns a Langfuse CallbackHandler if configured.
    Returns None if credentials are missing or the langfuse package is unavailable.
    """
    if not is_langfuse_enabled():
        return None

    try:
        from langfuse.callback import CallbackHandler

        return CallbackHandler(
            public_key=os.getenv("LANGFUSE_PUBLIC_KEY"),
            secret_key=os.getenv("LANGFUSE_SECRET_KEY"),
            host=os.getenv("LANGFUSE_HOST", "https://cloud.langfuse.com"),
        )
    except Exception as exc:
        logger.warning("Could not initialize Langfuse CallbackHandler: %s", exc)
        return None
