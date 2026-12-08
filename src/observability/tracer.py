from __future__ import annotations

from contextlib import contextmanager
import logging
import os
from typing import Any, Iterator

logger = logging.getLogger("observability.tracer")


def is_langfuse_enabled() -> bool:
    """Checks whether valid Langfuse credentials are configured in the environment."""
    public_key = os.getenv("LANGFUSE_PUBLIC_KEY")
    secret_key = os.getenv("LANGFUSE_SECRET_KEY")
    return bool(public_key and secret_key and not public_key.startswith("your_"))


def _ensure_langfuse_client() -> Any | None:
    """Initializes the Langfuse client singleton from environment variables."""
    if not is_langfuse_enabled():
        return None

    from langfuse import Langfuse

    return Langfuse(
        public_key=os.getenv("LANGFUSE_PUBLIC_KEY"),
        secret_key=os.getenv("LANGFUSE_SECRET_KEY"),
        host=os.getenv("LANGFUSE_BASE_URL", "https://cloud.langfuse.com"),
    )


def get_langfuse_callback() -> Any | None:
    """
    Instantiates and returns a Langfuse CallbackHandler if configured.
    Returns None if credentials are missing or the langfuse package is unavailable.
    """
    if not is_langfuse_enabled():
        return None

    try:
        from langfuse.langchain import CallbackHandler

        _ensure_langfuse_client()
        return CallbackHandler(
            public_key=os.getenv("LANGFUSE_PUBLIC_KEY"),
        )
    except Exception as exc:
        logger.warning("Could not initialize Langfuse CallbackHandler: %s", exc)
        return None


@contextmanager
def trace_llm_generation(
    name: str,
    *,
    model: str | None = None,
    input_data: Any = None,
) -> Iterator[Any]:
    """Records a Langfuse generation observation if tracing is enabled; no-op otherwise."""
    if not is_langfuse_enabled():
        yield None
        return

    cm = None
    try:
        from langfuse import get_client

        client = get_client()
        cm = client.start_as_current_observation(
            as_type="generation",
            name=name,
            model=model,
            input=input_data,
        )
        gen = cm.__enter__()
    except Exception as exc:
        logger.warning("Could not start Langfuse generation: %s", exc)
        yield None
        return

    exc_info: tuple[Any, Any, Any] = (None, None, None)
    try:
        yield gen
    except BaseException as exc:
        exc_info = (type(exc), exc, exc.__traceback__)
        try:
            gen.update(level="ERROR", status_message=str(exc))
        except Exception:
            pass
        raise
    finally:
        try:
            cm.__exit__(*exc_info)
        except Exception as exc:
            logger.warning("Could not close Langfuse generation: %s", exc)


def record_generation_output(gen: Any, response_data: dict[str, Any]) -> None:
    """Updates a Langfuse generation with output message and token usage."""
    if gen is None:
        return

    try:
        choices = response_data.get("choices")
        output = (
            choices[0].get("message", choices[0])
            if isinstance(choices, list) and choices
            else response_data
        )
        usage = response_data.get("usage")
        usage_details: dict[str, int] | None = None
        if isinstance(usage, dict):
            mapped = {
                dst: int(usage[src])
                for src, dst in (
                    ("prompt_tokens", "input"),
                    ("completion_tokens", "output"),
                    ("total_tokens", "total"),
                )
                if isinstance(usage.get(src), (int, float))
            }
            if mapped:
                usage_details = mapped

        gen.update(output=output, usage_details=usage_details)
    except Exception as exc:
        logger.warning("Could not update Langfuse generation output: %s", exc)
