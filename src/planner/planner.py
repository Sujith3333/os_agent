"""
Planner node.

Calls GLM-4.7-Flash hosted on Cloudflare Workers AI via LLMClient
(async httpx, pooled + retried -- see client.py), and returns a validated
Plan object (see schema.py). This is the ONLY node in the whole graph that
talks to an LLM.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from dotenv import load_dotenv
from pydantic import ValidationError

from .llm_client import LLMClient, LLMError
from .prompts import SYSTEM_PROMPT, build_user_message
from .schema import PLAN_JSON_SCHEMA, Plan

# Ensure environment variables are loaded
load_dotenv()

logger = logging.getLogger("planner")


class PlannerError(Exception):
    """Raised when the Planner fails to produce a valid Plan after retries."""


class Planner:
    def __init__(
        self,
        client: LLMClient | None = None,
        model: str | None = None,
        max_schema_retries: int = 2,
        temperature: float = 0.2,
        prompt_updater: Any | None = None,
        enable_few_shot: bool = True,
    ) -> None:
        # Owns its own transport client by default; can be injected for
        # tests or to share one pooled client across multiple planners.
        self._client = client or LLMClient()
        self._owns_client = client is None
        self.model = model or os.getenv("DEFAULT_MODEL", "@cf/zai-org/glm-4.7-flash")
        self.max_schema_retries = max_schema_retries
        self.temperature = temperature
        self.enable_few_shot = enable_few_shot
        self._prompt_updater = prompt_updater

    async def plan(self, query: str, context: str | None = None) -> Plan:
        """
        Turns a user query into a validated Plan. Retries on malformed JSON
        / schema-validation failure up to `max_schema_retries` times before
        raising. Transport-level retries (429/5xx/timeouts) are handled
        separately, inside LLMClient.
        """
        system_prompt = SYSTEM_PROMPT
        if self.enable_few_shot and self._prompt_updater is not None:
            try:
                system_prompt = await self._prompt_updater.get_planner_system_prompt(query)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "Prompt updater retrieval error (%s); using default static prompt.",
                    exc,
                )
                system_prompt = SYSTEM_PROMPT

        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": build_user_message(query, context)},
        ]

        logger.info("Drafting plan for query: '%s'", query)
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
            logger.info("Cloudflare AI raw output:\n%s", raw)

            try:
                plan = self._parse_and_validate(raw, query)
                if plan.clarification_needed:
                    logger.info("Planner requested clarification: '%s'", plan.clarification_needed)
                else:
                    logger.info("Successfully drafted plan with %d step(s)", len(plan.steps))
                return plan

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

    async def warmup(self) -> None:
        """Pre-warms the underlying HTTP connection pool."""
        await self._client.warmup()

    async def aclose(self) -> None:
        """Closes the underlying transport client and prompt updater, if this Planner owns them."""
        if self._owns_client:
            await self._client.close()
        if self._prompt_updater and hasattr(self._prompt_updater, "aclose"):
            await self._prompt_updater.aclose()
        elif (
            self._prompt_updater
            and hasattr(self._prompt_updater, "embeddings")
            and hasattr(self._prompt_updater.embeddings, "close")
        ):
            await self._prompt_updater.embeddings.close()

