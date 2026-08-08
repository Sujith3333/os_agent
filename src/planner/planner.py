"""
Planner node.

Calls GLM-4.7-Flash hosted on Cloudflare Workers AI via LLM_Client
(async httpx, pooled + retried -- see llm_client.py), and returns a validated
Plan object (see schema.py). This is the ONLY node in the whole graph that
talks to an LLM.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from pydantic import ValidationError

from .llm_client import LLM_Client, LLMError
from .prompts import SYSTEM_PROMPT, build_user_message
from .schema import PLAN_JSON_SCHEMA, Plan

logger = logging.getLogger("planner")

CF_MODEL_ID = "@cf/zhipuai/glm-4.7-flash"


class PlannerError(Exception):
    """Raised when the Planner fails to produce a valid Plan after retries."""


class Planner:
    def __init__(
        self,
        client: LLM_Client | None = None,
        model: str = CF_MODEL_ID,
        max_schema_retries: int = 2,
        temperature: float = 0.2,
    ) -> None:
        # Owns its own transport client by default; can be injected for
        # tests or to share one pooled client across multiple planners.
        self._client = client or LLM_Client()
        self._owns_client = client is None
        self.model = model
        self.max_schema_retries = max_schema_retries
        self.temperature = temperature

    async def plan(self, query: str, context: str | None = None) -> Plan:
        """
        Turns a user query into a validated Plan. Retries on malformed JSON
        / schema-validation failure up to `max_schema_retries` times before
        raising. Transport-level retries (429/5xx/timeouts) are handled
        separately, inside LLM_Client.
        """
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
                # Transport already exhausted its own retries -- not a
                # schema problem, no point retrying here. Fail loudly.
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
                # Feed the error back to the model so it can self-correct.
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
        # Defensive strip in case the model wraps output in markdown fences
        # despite json_schema mode (some open-weight models still do this).
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:].strip()

        data = json.loads(cleaned)
        plan = Plan.model_validate(data)

        if plan.query != query:
            # Model sometimes paraphrases the query field -- don't trust it,
            # always pin the plan to the actual original query.
            plan.query = query

        return plan

    async def aclose(self) -> None:
        """Closes the underlying transport client, if this Planner owns it."""
        if self._owns_client:
            await self._client.close()
