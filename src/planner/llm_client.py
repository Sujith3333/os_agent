from __future__ import annotations

import asyncio
import logging
import os
from typing import Any
import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("planner.client")

RETRIABLE_STATUS_CODES = {429, 500, 502, 503, 504}

class LLMError(Exception):
    """Raised after retries are exhausted or on a non-retriable HTTP error."""


class LLMClient:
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
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=10.0),
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
        )

    async def chat_completion(self, payload: dict[str, Any]) -> dict[str, Any]:
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                response = await self._http.post(
                    self._url, headers=self._headers, json=payload
                )
                response.raise_for_status()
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
                await asyncio.sleep(2**attempt)

        raise LLMError(f"Exhausted retries: {last_exc}")

    async def close(self) -> None:
        await self._http.aclose()

    async def __aenter__(self) -> "LLMClient":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.close()
