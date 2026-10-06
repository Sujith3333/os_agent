"""
Dynamic Prompt Updater.

Retrieves relevant few-shot examples from the Qdrant vector store and
injects them into the Planner system prompt. Seamlessly falls back to
the default static system prompt if no relevant matches exist (score < threshold)
or if the embedding/vector search encounters any transient issue.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from src.planner.prompts import SYSTEM_PROMPT, build_planner_system_prompt
from .embeddings import CloudflareEmbeddings
from .vector_store import VectorStore

logger = logging.getLogger("memory.prompt_updater")


class FewShotPromptUpdater:
    """
    Coordinates query embedding, vector similarity retrieval, and dynamic
    prompt assembly for the Planner node.
    """

    def __init__(
        self,
        vector_store: VectorStore | None = None,
        embeddings: CloudflareEmbeddings | None = None,
        min_score: float = 0.75,
        top_k: int = 3,
        step_threshold: int = 10,
    ) -> None:
        self.vector_store = vector_store or VectorStore()
        self.embeddings = embeddings or CloudflareEmbeddings()
        self.min_score = min_score
        self.top_k = top_k
        self.step_threshold = step_threshold

    async def get_planner_system_prompt(self, query: str) -> str:
        """
        Embeds the incoming user query, searches Qdrant for similar historical
        examples, and formats them into the Planner system prompt.

        If steps_count exceeds step_threshold (10), only 1 example is included.
        Otherwise, at most 2 examples are included.

        Falls back to default SYSTEM_PROMPT if:
        1. No matches meet the min_score threshold (0.75).
        2. Embedding or vector search fails.
        """
        try:
            query_vector = await self.embeddings.embed_query(query)
            matches = self.vector_store.search(
                query_vector=query_vector,
                limit=self.top_k,
                score_threshold=self.min_score,
            )

            if not matches:
                logger.info(
                    "No vector matches found above threshold %.2f; using default system prompt.",
                    self.min_score,
                )
                return SYSTEM_PROMPT

            # Option A: Cumulative Step Budget
            # Iterate through top_k (3) matches and add as many as fit under step_threshold (10).
            selected_matches: list[dict[str, Any]] = []
            total_steps = 0

            for m in matches:
                steps = m.get("steps_count")
                if steps is None:
                    steps = len(m.get("plan", {}).get("steps", []))

                # If the first match alone exceeds threshold, include only that 1 example
                if not selected_matches and steps > self.step_threshold:
                    selected_matches.append(m)
                    total_steps += steps
                    logger.info(
                        "Top match alone has %d steps (> threshold %d); showing only 1 example.",
                        steps,
                        self.step_threshold,
                    )
                    break

                # If adding this match would exceed the step budget, stop adding more
                if total_steps + steps > self.step_threshold:
                    logger.info(
                        "Adding match with %d steps would exceed step budget (%d + %d > %d); stopping at %d example(s).",
                        steps,
                        total_steps,
                        steps,
                        self.step_threshold,
                        len(selected_matches),
                    )
                    break

                selected_matches.append(m)
                total_steps += steps

            examples_str = self._format_examples(selected_matches)
            dynamic_prompt = build_planner_system_prompt(examples_str)

            logger.info(
                "Dynamically injected %d few-shot example(s) into Planner prompt (scores: %s)",
                len(selected_matches),
                [round(m["score"], 3) for m in selected_matches],
            )
            return dynamic_prompt

        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "Dynamic few-shot retrieval failed (%s); falling back to default system prompt.",
                exc,
            )
            return SYSTEM_PROMPT

    @staticmethod
    def _format_examples(matches: list[dict[str, Any]]) -> str:
        """
        Formats retrieved matches into the few-shot string format expected by
        the Planner prompt.
        """
        blocks = []
        for m in matches:
            q = m.get("query", "")
            plan = m.get("plan", {})
            plan_json = json.dumps(plan, indent=2)
            blocks.append(f'User request: "{q}"\n{plan_json}')

        return "\n\n".join(blocks)

    async def aclose(self) -> None:
        """Closes embeddings client and vector store connections."""
        if hasattr(self.embeddings, "close"):
            await self.embeddings.close()
        if hasattr(self.vector_store, "close"):
            self.vector_store.close()

