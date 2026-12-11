"""Configurable embedding generation service (OpenAI-compatible or deterministic local vectors)."""

from __future__ import annotations

import hashlib
import logging
import math
import re
from typing import Optional

from openai import AsyncOpenAI

from app.core.config import Settings, get_settings
from app.models.domain import CodeChunk

logger = logging.getLogger(__name__)


def _tokenize_code(text: str) -> list[str]:
    """Split code into lowercase words, CamelCase parts, and snake_case parts."""
    raw_tokens = re.findall(r"[A-Za-z0-9_]+", text)
    tokens: list[str] = []
    for tok in raw_tokens:
        tokens.append(tok.lower())
        # Split CamelCase & snake_case
        parts = re.sub(r"([a-z])([A-Z])", r"\1 \2", tok).replace("_", " ").split()
        for part in parts:
            p = part.lower()
            if len(p) >= 2:
                tokens.append(p)
    return tokens


def deterministic_embed(text: str, dimension: int = 384) -> list[float]:
    """
    Generate a deterministic, L2-normalized feature-hashed vector embedding for code/queries.
    Provides reliable offline/test semantic retrieval with zero external API dependencies.
    """
    vec = [0.0] * dimension
    tokens = _tokenize_code(text)
    if not tokens:
        vec[0] = 1.0
        return vec

    for tok in tokens:
        digest = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dimension
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        weight = 1.0 + math.log1p(len(tok)) * 0.25
        vec[idx] += sign * weight

    # Bigram boost for phrase/identifier sequence matching
    for i in range(len(tokens) - 1):
        bigram = f"{tokens[i]}::{tokens[i + 1]}"
        digest = hashlib.blake2b(bigram.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(digest[:4], "little") % dimension
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[idx] += sign * 0.75

    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


class EmbeddingService:
    """Dedicated embedding service separate from the Grok reasoning provider."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self.settings = settings or get_settings()
        self._client: Optional[AsyncOpenAI] = None

    def _get_client(self) -> AsyncOpenAI:
        if self._client is None:
            self._client = AsyncOpenAI(
                api_key=self.settings.embedding_api_key,
                base_url=self.settings.embedding_base_url,
                timeout=60.0,
            )
        return self._client

    @staticmethod
    def format_chunk_for_embedding(chunk: CodeChunk) -> str:
        header = (
            f"File: {chunk.file_path} | Language: {chunk.language} | "
            f"Symbol: {chunk.symbol_type} {chunk.symbol_name}"
        )
        if chunk.parent_symbol:
            header += f" | Parent: {chunk.parent_symbol}"
        return f"{header}\n{chunk.content}"[:6000]

    async def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        if (
            self.settings.embedding_provider == "openai_compatible"
            and self.settings.embedding_api_key.strip()
        ):
            try:
                client = self._get_client()
                vectors: list[list[float]] = []
                batch_size = 64
                for i in range(0, len(texts), batch_size):
                    batch = [t[:8000] if t.strip() else "empty" for t in texts[i : i + batch_size]]
                    resp = await client.embeddings.create(
                        model=self.settings.embedding_model,
                        input=batch,
                    )
                    for item in resp.data:
                        vectors.append(list(item.embedding))
                return vectors
            except Exception as exc:
                logger.warning(
                    "External embedding provider failed (%s); falling back to deterministic embeddings.",
                    exc,
                )

        return [
            deterministic_embed(text, dimension=self.settings.embedding_dimension)
            for text in texts
        ]

    async def embed_query(self, query: str) -> list[float]:
        vecs = await self.embed_texts([query])
        return vecs[0]
