"""Qdrant vector storage, payload indexing, and semantic/hybrid code retrieval."""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels

from app.core.config import Settings, get_settings
from app.models.domain import CodeChunk

logger = logging.getLogger(__name__)


class QdrantVectorStore:
    """Manages code chunk embeddings in Qdrant with hybrid lexical+semantic retrieval."""

    def __init__(
        self,
        url: str = ":memory:",
        api_key: str = "",
        collection_name: str = "repository_code_chunks",
        vector_size: int = 384,
    ) -> None:
        self.collection_name = collection_name
        self.vector_size = vector_size
        self._is_remote = url.startswith("http://") or url.startswith("https://")
        if url == ":memory:":
            self.client = QdrantClient(location=":memory:")
        elif self._is_remote:
            self.client = QdrantClient(url=url, api_key=api_key or None)
        else:
            self.client = QdrantClient(path=url)
        self._initialized = False

    def ensure_collection(self) -> None:
        if self._initialized:
            return
        collections = [c.name for c in self.client.get_collections().collections]
        if self.collection_name not in collections:
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config=qmodels.VectorParams(
                    size=self.vector_size,
                    distance=qmodels.Distance.COSINE,
                ),
            )
            if self._is_remote:
                for field_name in (
                    "repository_id",
                    "file_path",
                    "language",
                    "symbol_type",
                    "symbol_name",
                ):
                    try:
                        self.client.create_payload_index(
                            collection_name=self.collection_name,
                            field_name=field_name,
                            field_schema=qmodels.PayloadSchemaType.KEYWORD,
                        )
                    except Exception:
                        pass
        self._initialized = True

    def upsert_chunks(self, chunks: list[CodeChunk], vectors: list[list[float]]) -> int:
        if not chunks:
            return 0
        self.ensure_collection()
        points = []
        for chunk, vec in zip(chunks, vectors):
            payload = {
                "chunk_id": chunk.chunk_id,
                "repository_id": chunk.repository_id,
                "file_path": chunk.file_path,
                "language": chunk.language,
                "symbol_name": chunk.symbol_name,
                "symbol_type": chunk.symbol_type,
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
                "parent_symbol": chunk.parent_symbol,
                "imports": chunk.imports,
                "signature": chunk.signature,
                "docstring": chunk.docstring,
                "referenced_symbols": chunk.referenced_symbols,
                "content": chunk.content,
                "content_hash": chunk.content_hash,
                "commit_sha": chunk.commit_sha,
            }
            points.append(
                qmodels.PointStruct(
                    id=chunk.chunk_id,
                    vector=vec,
                    payload=payload,
                )
            )
        batch_size = 100
        for i in range(0, len(points), batch_size):
            self.client.upsert(
                collection_name=self.collection_name,
                points=points[i : i + batch_size],
            )
        return len(points)

    def delete_repository_chunks(self, repository_id: str) -> None:
        self.ensure_collection()
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=qmodels.FilterSelector(
                filter=qmodels.Filter(
                    must=[
                        qmodels.FieldCondition(
                            key="repository_id",
                            match=qmodels.MatchValue(value=repository_id),
                        )
                    ]
                )
            ),
        )

    def delete_file_chunks(self, repository_id: str, file_path: str) -> None:
        self.ensure_collection()
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=qmodels.FilterSelector(
                filter=qmodels.Filter(
                    must=[
                        qmodels.FieldCondition(
                            key="repository_id",
                            match=qmodels.MatchValue(value=repository_id),
                        ),
                        qmodels.FieldCondition(
                            key="file_path",
                            match=qmodels.MatchValue(value=file_path),
                        ),
                    ]
                )
            ),
        )

    def _build_filter(
        self,
        repository_id: str,
        language: Optional[str] = None,
        symbol_type: Optional[str] = None,
        file_path: Optional[str] = None,
        symbol_name: Optional[str] = None,
    ) -> qmodels.Filter:
        conditions = [
            qmodels.FieldCondition(
                key="repository_id",
                match=qmodels.MatchValue(value=repository_id),
            )
        ]
        if language:
            conditions.append(
                qmodels.FieldCondition(key="language", match=qmodels.MatchValue(value=language))
            )
        if symbol_type:
            conditions.append(
                qmodels.FieldCondition(
                    key="symbol_type", match=qmodels.MatchValue(value=symbol_type)
                )
            )
        if file_path:
            conditions.append(
                qmodels.FieldCondition(key="file_path", match=qmodels.MatchValue(value=file_path))
            )
        if symbol_name:
            conditions.append(
                qmodels.FieldCondition(
                    key="symbol_name", match=qmodels.MatchValue(value=symbol_name)
                )
            )
        return qmodels.Filter(must=conditions)

    def semantic_search(
        self,
        repository_id: str,
        query_vector: list[float],
        limit: int = 10,
        language: Optional[str] = None,
        symbol_type: Optional[str] = None,
        file_path: Optional[str] = None,
        symbol_name: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        self.ensure_collection()
        q_filter = self._build_filter(
            repository_id=repository_id,
            language=language,
            symbol_type=symbol_type,
            file_path=file_path,
            symbol_name=symbol_name,
        )
        response = self.client.query_points(
            collection_name=self.collection_name,
            query=query_vector,
            query_filter=q_filter,
            limit=limit,
            with_payload=True,
        )
        results: list[dict[str, Any]] = []
        for point in response.points:
            payload = dict(point.payload or {})
            payload["score"] = float(point.score)
            results.append(payload)
        return results

    def scroll_chunks(
        self,
        repository_id: str,
        language: Optional[str] = None,
        symbol_type: Optional[str] = None,
        file_path: Optional[str] = None,
        symbol_name: Optional[str] = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        self.ensure_collection()
        q_filter = self._build_filter(
            repository_id=repository_id,
            language=language,
            symbol_type=symbol_type,
            file_path=file_path,
            symbol_name=symbol_name,
        )
        points, _ = self.client.scroll(
            collection_name=self.collection_name,
            scroll_filter=q_filter,
            limit=limit,
            with_payload=True,
            with_vectors=False,
        )
        return [dict(p.payload or {}) for p in points]

    def keyword_search(
        self,
        repository_id: str,
        query: str,
        limit: int = 10,
        language: Optional[str] = None,
        symbol_type: Optional[str] = None,
        file_path: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Exact identifier & keyword scoring over stored chunks for repository_id."""
        chunks = self.scroll_chunks(
            repository_id=repository_id,
            language=language,
            symbol_type=symbol_type,
            file_path=file_path,
            limit=2000,
        )
        tokens = [t.lower() for t in re.findall(r"[A-Za-z0-9_]{2,}", query)]
        raw_lower = query.strip().lower()
        scored: list[tuple[float, dict[str, Any]]] = []
        for chunk in chunks:
            content = (chunk.get("content") or "").lower()
            sym = (chunk.get("symbol_name") or "").lower()
            fpath = (chunk.get("file_path") or "").lower()
            score = 0.0
            if raw_lower and raw_lower in content:
                score += 4.0
            if raw_lower and raw_lower == sym:
                score += 6.0
            for tok in tokens:
                if tok == sym:
                    score += 3.5
                elif tok in sym:
                    score += 2.0
                if tok in fpath:
                    score += 1.0
                hits = content.count(tok)
                if hits:
                    score += min(hits, 5) * 0.6
            if score > 0:
                item = dict(chunk)
                item["score"] = round(score, 4)
                scored.append((score, item))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [item for _, item in scored[:limit]]

    def hybrid_search(
        self,
        repository_id: str,
        query: str,
        query_vector: list[float],
        limit: int = 10,
        language: Optional[str] = None,
        symbol_type: Optional[str] = None,
        file_path: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        """Reciprocal Rank Fusion combining semantic vector retrieval and exact keyword search."""
        semantic_hits = self.semantic_search(
            repository_id=repository_id,
            query_vector=query_vector,
            limit=max(limit * 2, 15),
            language=language,
            symbol_type=symbol_type,
            file_path=file_path,
        )
        keyword_hits = self.keyword_search(
            repository_id=repository_id,
            query=query,
            limit=max(limit * 2, 15),
            language=language,
            symbol_type=symbol_type,
            file_path=file_path,
        )

        rrf_k = 60.0
        combined: dict[str, dict[str, Any]] = {}
        scores: dict[str, float] = {}

        for rank, item in enumerate(semantic_hits):
            cid = item["chunk_id"]
            combined[cid] = item
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (rrf_k + rank + 1)

        for rank, item in enumerate(keyword_hits):
            cid = item["chunk_id"]
            if cid not in combined:
                combined[cid] = item
            scores[cid] = scores.get(cid, 0.0) + 1.2 / (rrf_k + rank + 1)

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        results = []
        for cid, rrf_score in ranked:
            entry = dict(combined[cid])
            entry["score"] = round(rrf_score, 6)
            results.append(entry)
        return results


_vector_store: Optional[QdrantVectorStore] = None


def get_vector_store(settings: Optional[Settings] = None) -> QdrantVectorStore:
    global _vector_store
    cfg = settings or get_settings()
    if _vector_store is None:
        _vector_store = QdrantVectorStore(
            url=cfg.qdrant_url,
            api_key=cfg.qdrant_api_key,
            collection_name=cfg.qdrant_collection,
            vector_size=cfg.embedding_dimension,
        )
    return _vector_store


def reset_vector_store(store: Optional[QdrantVectorStore] = None) -> None:
    global _vector_store
    _vector_store = store
