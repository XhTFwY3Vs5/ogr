"""Shared local Ollama embedding factory for on-grid ingestion and off-grid querying."""

from __future__ import annotations

from typing import Any

from lightrag.utils import EmbeddingFunc
import numpy as np
import ollama

from ogr.config import Settings

EMBEDDING_DIM = 768
EMBEDDING_MAX_TOKEN_SIZE = 8192


def _extract_embeddings(response: Any) -> list[list[float]]:
    """Extract embedding vectors from an Ollama EmbedResponse or dict payload."""
    embeddings = getattr(response, "embeddings", None)
    if embeddings is None and isinstance(response, dict):
        embeddings = response.get("embeddings")
    if embeddings is None:
        raise ValueError("Ollama embed response did not include 'embeddings'")
    return [list(vector) for vector in embeddings]


def build_local_embedding_func(settings: Settings) -> EmbeddingFunc:
    """Build a LightRAG EmbeddingFunc backed exclusively by local Ollama."""

    async def _embed_texts(texts: list[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, EMBEDDING_DIM), dtype=np.float32)

        client = ollama.AsyncClient(host=settings.ollama_host)
        response = await client.embed(
            model=settings.embed_model,
            input=list(texts),
            keep_alive=settings.ollama_keep_alive,
        )
        return np.asarray(_extract_embeddings(response), dtype=np.float32)

    return EmbeddingFunc(
        embedding_dim=EMBEDDING_DIM,
        max_token_size=EMBEDDING_MAX_TOKEN_SIZE,
        model_name=settings.embed_model,
        func=_embed_texts,
    )
