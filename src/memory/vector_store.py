"""
Qdrant Vector Store for Few-Shot Planner Examples.

Manages embedded local Qdrant storage, collection lifecycle, and similarity
search over verified execution plans.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from qdrant_client import QdrantClient, models

load_dotenv()

logger = logging.getLogger("memory.vector_store")

DEFAULT_COLLECTION_NAME = "GOLD_PLANS"
DEFAULT_VECTOR_SIZE = 1024  # Dimension Size for @cf/baai/bge-m3 embeddings


class VectorStore:
    """
    Local Qdrant vector database client for planner few-shot retrieval.
    Operates in embedded disk mode pointing to VECTOR_STORE_PATH.
    """

    def __init__(
        self,
        path: str | None = None,
        collection_name: str = DEFAULT_COLLECTION_NAME,
        vector_size: int = DEFAULT_VECTOR_SIZE,
        distance: models.Distance = models.Distance.COSINE,
    ) -> None:
        self.path = path or os.getenv("VECTOR_STORE_PATH", "data/vector_store/qdrant")
        self.collection_name = collection_name
        self.vector_size = vector_size
        self.distance = distance

        # Ensure directory exists if using disk path (not :memory:)
        if self.path != ":memory:":
            os.makedirs(self.path, exist_ok=True)

        self._client = QdrantClient(path=self.path)
        self._ensure_collection()

    def _ensure_collection(self) -> None:
        """Ensures the target collection exists with the required vector configuration."""
        collections = self._client.get_collections().collections
        exists = any(c.name == self.collection_name for c in collections)

        if not exists:
            logger.info(
                "Creating Qdrant collection '%s' (dim=%d, distance=%s)",
                self.collection_name,
                self.vector_size,
                self.distance.name,
            )
            self._client.create_collection(
                collection_name=self.collection_name,
                vectors_config=models.VectorParams(
                    size=self.vector_size,
                    distance=self.distance,
                ),
            )

    def count(self) -> int:
        """Returns the number of points in the collection."""
        res = self._client.count(collection_name=self.collection_name)
        return res.count

    def add_example(
        self,
        query: str,
        plan: dict[str, Any],
        vector: list[float],
        created_at: str | None = None,
    ) -> str:
        """
        Upserts a single user query and its verified plan into the vector store.
        Stores query, plan, steps_count, and created_at in the payload.
        """
        point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, query))
        # Reason for using UUID5
        # Qdrant strictly requires every point ID to be a valid UUID (it rejects plain text like "kill_chrome"), but if you use random uuid4(), it generates a
        # new ID every time you re-run your app, creating duplicate copies of the same vector in your database.
        # Using uuid5(NAMESPACE, text) hashes the text so the exact same query always produces the exact same UUID, ensuring Qdrant safely updates the existing
        # point instead of creating duplicates.
        # ──────
        # ### Example:
        # import uuid
        # query = "kill chrome"

        # # uuid4() generates a DIFFERENT random ID every single run (causes duplicates in Qdrant)
        # print(uuid.uuid4())  # Run 1: e2f190e8-8b77-44f2-959c-3094191cbbfa
        # print(uuid.uuid4())  # Run 2: a43257bc-4927-463d-82d4-1a92a5433ce1 -> (Duplicate created!)

        # # uuid5() generates the EXACT SAME ID every single run (prevents duplicates)
        # print(uuid.uuid5(uuid.NAMESPACE_DNS, query))  # Run 1: 04d5cb7f-a634-5f50-bc41-2c9dddfd87e0
        # print(uuid.uuid5(uuid.NAMESPACE_DNS, query))  # Run 2: 04d5cb7f-a634-5f50-bc41-2c9dddfd87e0 -> (Overwrites cleanly!)

        steps = plan.get("steps", []) if isinstance(plan, dict) else []
        steps_count = len(steps)
        ts = created_at or datetime.now(timezone.utc).isoformat()
        payload = {
            "query": query,
            "plan": plan,
            "steps_count": steps_count,
            "created_at": ts,
        }

        self._client.upsert(
            collection_name=self.collection_name,
            points=[
                models.PointStruct(
                    id=point_id,
                    vector=vector,
                    payload=payload,
                )
            ],
        )
        logger.info("Indexed example in Qdrant: '%s' (ID=%s, steps=%d, created_at=%s)", query, point_id, steps_count, ts)
        return point_id

    def add_examples_batch(
        self,
        examples: list[dict[str, Any]],
        vectors: list[list[float]],
    ) -> int:
        """
        Batch-upserts examples and their corresponding embedding vectors.
        Stores query, plan, steps_count, and created_at in the payload for each.
        """
        if len(examples) != len(vectors):
            raise ValueError(
                f"Mismatch between number of examples ({len(examples)}) and vectors ({len(vectors)})"
            )

        now_iso = datetime.now(timezone.utc).isoformat()
        points = []
        for ex, vec in zip(examples, vectors):
            q = ex["query"]
            plan = ex.get("plan", {})
            steps = plan.get("steps", []) if isinstance(plan, dict) else []
            steps_count = ex.get("steps_count", len(steps))
            ts = ex.get("created_at") or now_iso
            point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, q))
            payload = {
                "query": q,
                "plan": plan,
                "steps_count": steps_count,
                "created_at": ts,
            }
            points.append(models.PointStruct(id=point_id, vector=vec, payload=payload))

        if points:
            self._client.upsert(collection_name=self.collection_name, points=points)
            logger.info("Batch-upserted %d points to collection '%s'", len(points), self.collection_name)

        return len(points)

    def search(
        self,
        query_vector: list[float],
        limit: int = 3,
        score_threshold: float = 0.75,
    ) -> list[dict[str, Any]]:
        """
        Performs vector similarity search against stored examples.
        Only returns matches with similarity score >= score_threshold.
        """
        res = self._client.query_points(
            collection_name=self.collection_name,
            query=query_vector,
            limit=limit,
            score_threshold=score_threshold,
        )

        matches = []
        for point in res.points:
            plan = point.payload.get("plan", {})
            steps = plan.get("steps", []) if isinstance(plan, dict) else []
            steps_count = point.payload.get("steps_count", len(steps))

            matches.append(
                {
                    "score": point.score,
                    "query": point.payload.get("query"),
                    "plan": plan,
                    "steps_count": steps_count,
                    "created_at": point.payload.get("created_at"),
                }
            )

        logger.info(
            "Found %d vector match(es) in '%s' (threshold=%.2f)",
            len(matches),
            self.collection_name,
            score_threshold,
        )
        return matches

    async def seed_if_empty(
        self,
        embeddings_client: Any,
        seed_file: str | None = None,
    ) -> int:
        """
        If the collection is empty, loads seed examples from JSON file,
        computes their embeddings, and indexes them into Qdrant.
        """
        current_count = self.count()
        if current_count > 0:
            logger.debug(
                "Collection '%s' already contains %d points; skipping seed.",
                self.collection_name,
                current_count,
            )
            return current_count

        default_seed_path = Path("data/gold_dataset.json")
        file_path = Path(seed_file) if seed_file else default_seed_path

        if not file_path.exists():
            logger.warning("Seed file '%s' not found; skipping seed initialization.", file_path)
            return 0

        logger.info("Loading seed examples from '%s'...", file_path)
        with open(file_path, "r", encoding="utf-8") as f:
            seed_items: list[dict] = json.load(f)

        if not seed_items:
            return 0

        queries = [item["query"] for item in seed_items]
        logger.info("Generating embeddings for %d seed examples...", len(queries))
        vectors = await embeddings_client.embed_texts(queries)

        self.add_examples_batch(seed_items, vectors)
        logger.info("Successfully seeded %d few-shot examples into Qdrant.", len(seed_items))
        return len(seed_items)

    def clear(self) -> None:
        """Deletes and recreates the collection."""
        self._client.delete_collection(collection_name=self.collection_name)
        self._ensure_collection()
        logger.info("Cleared Qdrant collection '%s'", self.collection_name)

    def close(self) -> None:
        """Closes the underlying Qdrant client, releasing disk locks."""
        if hasattr(self._client, "close"):
            self._client.close()
            logger.info("Closed Qdrant vector store connection")

