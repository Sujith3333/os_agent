from __future__ import annotations

import json
import logging
from typing import Any
from pydantic import ValidationError

from .llm_client import LLMClient, LLMError
from .prompts import SYSTEM_PROMPT, build_user_message
from .schema import PLAN_JSON_SCHEMA, Plan

import os
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("planner")

CF_MODEL_ID = os.getenv("DEFAULT_MODEL", "@cf/zhipuai/glm-4.7-flash")


class PlannerError(Exception):
    """Raised when the Planner fails to produce a valid Plan after retries."""


class Planner:
    def __init__(
        self,
        client: LLMClient | None = None,
        model: str = CF_MODEL_ID,
        max_schema_retries: int = 2,
        temperature: float = 0.2,
    ) -> None:
        self._client = client or LLMClient()
        self._owns_client = client is None
        self.model = model
        self.max_schema_retries = max_schema_retries
        self.temperature = temperature

    async def plan(self, query: str, context: str | None = None) -> Plan:
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_message(query, context)},
        ]

        last_error: Exception | None = None

        for attempt in range(1, self.max_schema_retries + 2):
            payload = {
                "model": self.model,
                "messages": messages,
                "temperature": self.temperature,
                "response_format": {
                    "type": "json_schema",
                    "json_schema": PLAN_JSON_SCHEMA,
                },
            }

            try:
                response = await self._client.chat_completion(payload)
            except LLMError as exc:
                raise PlannerError(f"Planner transport failure: {exc}") from exc

            raw = response["choices"][0]["message"].get("content")

            try:
                return self._parse_and_validate(raw, query)

            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                last_error = exc
                logger.warning(
                    "Planner attempt %d/%d failed schema validation: %s",
                    attempt, self.max_schema_retries + 1, exc,
                )
                messages.append({"role": "assistant", "content": str(raw)})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Your last response was not valid JSON matching "
                            f"the required schema. Error: {exc}. Respond "
                            "again with ONLY corrected JSON, no other text."
                        ),
                    }
                )
                continue

        raise PlannerError(
            f"Planner failed to produce a schema-valid plan after "
            f"{self.max_schema_retries + 1} attempts: {last_error}"
        )

    @staticmethod
    def _parse_and_validate(raw: str | None, query: str) -> Plan:
        if not raw:
            raise ValueError("empty response from model")

        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:].strip()

        data = json.loads(cleaned)
        plan = Plan.model_validate(data)

        if plan.query != query:
            plan.query = query

        return plan

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.close()
