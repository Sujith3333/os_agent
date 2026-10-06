"""
Summarizer -- the "Response" half of Audit Log & Response.

Uses a small, cheap model (llama-3.2-3b-instruct is summarization-tuned per
Meta's docs) rather than the Planner's GLM-4.7-Flash, since turning already-
structured execution results into 2-4 sentences of prose is a much easier
task than planning -- paying planner-tier cost here would be wasteful.

Plain text output, no response_format needed: there's no downstream code
that parses this beyond displaying it to the user, so JSON-schema
constraints would add cost with no benefit here (unlike the Planner, where
the schema is load-bearing for the whole safety pipeline).
"""

from __future__ import annotations

import logging
import os

from dotenv import load_dotenv

from .llm_client import LLMClient, LLMError
from .prompts import SUMMARY_SYSTEM_PROMPT, build_summary_user_message, build_refusal_user_message

load_dotenv()

logger = logging.getLogger("summarizer")

DEFAULT_SUMMARIZER_MODEL = "@cf/meta/llama-3.2-3b-instruct"
SUMMARY_MODEL_ID = os.getenv("SUMMARIZER_MODEL", os.getenv("SUMMARY_MODEL", DEFAULT_SUMMARIZER_MODEL))


class Summarizer:
    def __init__(
        self,
        client: LLMClient | None = None,
        model: str | None = None,
        temperature: float = 0.3,
    ) -> None:
        self._client = client or LLMClient()
        self._owns_client = client is None
        self.model = model or os.getenv("SUMMARIZER_MODEL", os.getenv("SUMMARY_MODEL", DEFAULT_SUMMARIZER_MODEL))
        self.temperature = temperature

    async def summarize(
        self, query: str, results: list[dict], escalated_step_ids: list[int]
    ) -> str:
        """
        Returns a plain-text summary. Falls back to a templated summary on
        any transport failure -- the user should never see raw plumbing
        errors here just because the cheap summarizer call failed;
        the task itself already succeeded or failed independently of this.
        """
        user_msg = build_summary_user_message(query, results, escalated_step_ids)
        step_summary = [
            f"Step {r.get('step_id')}: tool={r.get('tool')}, status={r.get('status')}"
            for r in results
        ]
        logger.info("Steps sent to summarizer model: %s", step_summary)
        logger.info("Final tool statements sent to summarizer model:\n%s", user_msg)

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            "temperature": self.temperature,
        }

        try:
            response = await self._client.chat_completion(payload)
            content = response["choices"][0]["message"].get("content")
            if content and content.strip():
                return content.strip()
        except LLMError as exc:
            logger.warning("Summarizer transport failure, falling back to template: %s", exc)

        return self._fallback_summary(results, escalated_step_ids)

    async def summarize_refusal(self, query: str, reason: str) -> str:
        """Uses the summary model to explain a policy/structural refusal politely without internal tracebacks."""
        refusal_msg = build_refusal_user_message(query, reason)
        logger.info("Final refusal statement sent to summarizer model:\n%s", refusal_msg)
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": SUMMARY_SYSTEM_PROMPT},
                {"role": "user", "content": refusal_msg},
            ],
            "temperature": self.temperature,
        }
        try:
            response = await self._client.chat_completion(payload)
            content = response["choices"][0]["message"].get("content")
            if content and content.strip():
                return content.strip()
        except LLMError as exc:
            logger.warning("Summarizer transport failure on refusal, falling back: %s", exc)

        return "I couldn't perform that action because the planned steps had invalid or disallowed behavior."

    @staticmethod
    def _fallback_summary(results: list[dict], escalated_step_ids: list[int]) -> str:
        if not results:
            return "No actions were performed."
        succeeded = sum(1 for r in results if r["status"] == "success" and r["verified"])
        msg = f"Completed {succeeded}/{len(results)} step(s)."
        if escalated_step_ids:
            msg += f" {len(escalated_step_ids)} step(s) failed after retries and need manual review."
        return msg

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.close()
