"""
Planner node.

Calls GLM-4.7-Flash hosted on Cloudflare Workers AI, using Cloudflare's
OpenAI-compatible /v1/chat/completions endpoint, and returns a validated
Plan object (see schema.py). This is the ONLY node in the whole graph that
talks to an LLM.
"""

from __future__ import annotations

import json
import logging
import os

from openai import OpenAI
from pydantic import ValidationError

from .prompts import SYSTEM_PROMPT, build_user_message
from .schema import PLAN_JSON_SCHEMA, Plan

logger = logging.getLogger("planner")

CF_MODEL_ID = "@cf/zhipuai/glm-4.7-flash"


class PlannerError(Exception):
    """Raised when the Planner fails to produce a valid Plan after retries."""


class Planner:
    def __init__(
        self,
        account_id: str | None = None,
        api_token: str | None = None,
        model: str = CF_MODEL_ID,
        max_retries: int = 2,
        temperature: float = 0.2,
    ) -> None:
        account_id = account_id or os.environ["CLOUDFLARE_ACCOUNT_ID"]
        api_token = api_token or os.environ["CLOUDFLARE_API_TOKEN"]

        # Cloudflare exposes an OpenAI-compatible endpoint per account:
        # https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1
        base_url = f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1"

        self.client = OpenAI(api_key=api_token, base_url=base_url)
        self.model = model
        self.max_retries = max_retries
        self.temperature = temperature

    def plan(self, query: str, context: str | None = None) -> Plan:
        """
        Turns a user query into a validated Plan. Retries on malformed JSON
        / schema-validation failure up to `max_retries` times before raising.
        """
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_message(query, context)},
        ]

        last_error: Exception | None = None

        for attempt in range(1, self.max_retries + 2):  # first try + retries
            try:
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=messages,
                    temperature=self.temperature,
                    response_format={
                        "type": "json_schema",
                        "json_schema": PLAN_JSON_SCHEMA,
                    },
                )
                raw = response.choices[0].message.content
                return self._parse_and_validate(raw, query)

            except (ValidationError, json.JSONDecodeError, ValueError) as exc:
                last_error = exc
                logger.warning(
                    "Planner attempt %d/%d failed validation: %s",
                    attempt,
                    self.max_retries + 1,
                    exc,
                )
                # Feed the error back to the model so it can self-correct.
                messages.append({"role": "assistant", "content": str(raw)})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "Your last response was not valid JSON matching the "
                            f"required schema. Error: {exc}. Respond again with "
                            "ONLY corrected JSON, no other text."
                        ),
                    }
                )
                continue

        raise PlannerError(
            f"Planner failed to produce a valid plan after "
            f"{self.max_retries + 1} attempts: {last_error}"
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
