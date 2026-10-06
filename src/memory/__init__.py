"""
Memory and Vector Store Package.

Provides vector storage (Qdrant), embedding generation (Cloudflare Workers AI
@cf/baai/bge-m3), and dynamic few-shot retrieval for the Planner.
"""

from .embeddings import CloudflareEmbeddings, EmbeddingError
from .vector_store import VectorStore
from .prompt_updater import FewShotPromptUpdater

__all__ = [
    "CloudflareEmbeddings",
    "EmbeddingError",
    "VectorStore",
    "FewShotPromptUpdater",
]
