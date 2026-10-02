"""
Async transport client for Cloudflare Workers AI's OpenAI-compatible
/v1/chat/completions endpoint.

This is the ONLY file in the project that speaks raw HTTP to Cloudflare.
planner.py depends on this for transport (pooling, retries, timeouts) and
handles prompt-building / schema validation itself -- keeping the two
concerns separate so each is independently testable.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any
import httpx
from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv()

logger = logging.getLogger("planner.client")

# HTTP status codes that represent transient errors where retrying may succeed:
# - 429: Too Many Requests (Rate Limited). The client has exceeded limit limits; retrying with backoff allows the quota to reset.
# - 500: Internal Server Error. The server encountered an unexpected error. Often transient.
# - 502: Bad Gateway. The gateway/proxy server received an invalid response from the upstream service.
# - 503: Service Unavailable. The server is temporarily overloaded or undergoing maintenance.
# - 504: Gateway Timeout. The gateway/proxy server timed out waiting for the upstream service.
RETRIABLE_STATUS_CODES = {
    429,  # Too Many Requests
    500,  # Internal Server Error
    502,  # Bad Gateway
    503,  # Service Unavailable
    504,  # Gateway Timeout
}


class LLMError(Exception):
    """Raised after retries are exhausted or on a non-retriable HTTP error."""


class LLMClient:
    """
    Thin async wrapper around Cloudflare's OpenAI-compatible chat completions
    endpoint. Owns connection pooling and retry/backoff so `Planner` doesn't
    have to.
    """

    def __init__(
        self,
        account_id: str | None = None,
        api_token: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int = 2,
    ) -> None:
        self.account_id = account_id or os.environ["CLOUDFLARE_ACCOUNT_ID"]
        self.api_token = api_token or os.environ["CLOUDFLARE_API_TOKEN"]
        self.max_retries = max_retries

        timeout = timeout_seconds or float(os.getenv("CF_TIMEOUT_SECONDS", "60"))
        self._url = (
            f"https://api.cloudflare.com/client/v4/accounts/"
            f"{self.account_id}/ai/v1/chat/completions"
        )
        self._headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
        }
        # One pooled client for the lifetime of this object -- reused across
        # every call instead of opening a new TCP+TLS connection each time.
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=10.0),
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
        )

    async def warmup(self) -> None:
        """Pre-warms the DNS, TCP, and TLS connection in the background."""
        try:
            await self._http.get("https://api.cloudflare.com/cdn-cgi/trace")
            logger.info("Cloudflare connection established and pre-warmed successfully")
        except Exception as exc:  # noqa: BLE001
            logger.warning("Warmup ping non-critical failure: %s", exc)

    async def chat_completion(self, payload: dict[str, Any]) -> dict[str, Any]:
        """
        POSTs `payload` to the chat completions endpoint with retry-with-
        backoff on retriable status codes (429/5xx) and timeouts. Raises
        LLMError on non-retriable errors or exhausted retries.
        Returns the parsed JSON response body.
        """
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                response = await self._http.post(
                    self._url, headers=self._headers, json=payload
                )
                response.raise_for_status()
                logger.info(
                    "Cloudflare AI HTTP %d response received (%d bytes)",
                    response.status_code, len(response.content)
                )
                return response.json()

            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                body = exc.response.text[:500]
                last_exc = exc

                if status not in RETRIABLE_STATUS_CODES or attempt == self.max_retries:
                    raise LLMError(
                        f"Cloudflare request failed (status={status}, attempt={attempt + 1}/{self.max_retries + 1}): {body}"
                    ) from exc

                backoff = 2**attempt
                logger.warning(
                    "Retriable error (status=%d) on attempt %d/%d, backing off %ds",
                    status, attempt + 1, self.max_retries + 1, backoff,
                )
                await asyncio.sleep(backoff)

            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt == self.max_retries:
                    raise LLMError(
                        f"Cloudflare request timed out after {self.max_retries + 1} attempts"
                    ) from exc
                backoff = 2**attempt
                logger.warning(
                    "Cloudflare request timed out on attempt %d/%d, backing off %ds...",
                    attempt + 1, self.max_retries + 1, backoff,
                )
                await asyncio.sleep(backoff)

        raise LLMError(f"Exhausted retries: {last_exc}")

    async def close(self) -> None:
        """Call on app shutdown to close the pooled connection cleanly."""
        await self._http.aclose()

    async def __aenter__(self) -> "LLMClient":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.close()
