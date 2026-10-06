"""
Cloudflare Workers AI Embeddings Client.

Dedicated async client for generating dense vector embeddings via Cloudflare's
Workers AI REST API (using '@cf/baai/bge-m3' by default, 1024 dimensions).
Kept separate from chat completions for clean modular separation of concerns.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any
import httpx
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("memory.embeddings")

RETRIABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class EmbeddingError(Exception):
    """Raised when embedding generation fails."""


class CloudflareEmbeddings:
    """
    Client for generating embeddings using Cloudflare Workers AI.
    Defaults to '@cf/baai/bge-m3' (1024 dimensions, up to 8192 tokens).
    """

    def __init__(
        self,
        account_id: str | None = None,
        api_token: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int = 2,
    ) -> None:
        self.account_id = account_id or os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
        self.api_token = api_token or os.environ.get("CLOUDFLARE_API_TOKEN", "")
        self.model = model or os.getenv("EMBEDDING_MODEL", "@cf/baai/bge-m3")
        self.max_retries = max_retries

        timeout = timeout_seconds or float(os.getenv("CF_TIMEOUT_SECONDS", "60"))
        self._url = (
            f"https://api.cloudflare.com/client/v4/accounts/"
            f"{self.account_id}/ai/run/{self.model}"
        )
        self._headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
        }
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=10.0),
            limits=httpx.Limits(max_keepalive_connections=5, max_connections=10),
        )

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """
        Generates embeddings for a batch of strings.
        Returns a list of 1024-dimensional float lists.
        """
        if not texts:
            return []

        payload = {"text": texts}
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                response = await self._http.post(
                    self._url, headers=self._headers, json=payload
                )
                response.raise_for_status()
                data = response.json()

                if not data.get("success", False) and "result" not in data:
                    raise EmbeddingError(f"Cloudflare embedding API error: {data}")

                result = data.get("result", {})
                embeddings = result.get("data")
                if embeddings is None:
                    raise EmbeddingError(f"Embedding response missing 'data': {data}")

                logger.info(
                    "Generated embeddings for %d text(s) using %s",
                    len(texts),
                    self.model,
                )
                return embeddings

            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                body = exc.response.text[:400]
                last_exc = exc

                if status not in RETRIABLE_STATUS_CODES or attempt == self.max_retries:
                    raise EmbeddingError(
                        f"Cloudflare embedding request failed (status={status}, attempt={attempt + 1}/{self.max_retries + 1}): {body}"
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
                    raise EmbeddingError(
                        f"Cloudflare embedding request timed out after {self.max_retries + 1} attempts"
                    ) from exc
                backoff = 2**attempt
                logger.warning(
                    "Embedding request timed out on attempt %d/%d, backing off %ds",
                    attempt + 1, self.max_retries + 1, backoff,
                )
                await asyncio.sleep(backoff)

        raise EmbeddingError(f"Exhausted retries for embeddings: {last_exc}")

    async def embed_query(self, text: str) -> list[float]:
        """
        Generates embedding for a single query string.
        """
        embeddings = await self.embed_texts([text])
        if not embeddings:
            raise EmbeddingError("Empty embedding returned for query")
        return embeddings[0]

    async def close(self) -> None:
        """Closes the underlying HTTP client."""
        await self._http.aclose()

    async def __aenter__(self) -> "CloudflareEmbeddings":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.close()
