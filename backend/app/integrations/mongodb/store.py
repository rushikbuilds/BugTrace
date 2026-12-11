"""Document store abstraction supporting both MongoDB (Motor) and in-memory storage."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Optional

from motor.motor_asyncio import AsyncIOMotorClient, AsyncIOMotorDatabase
from pymongo import ASCENDING, DESCENDING

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

COLLECTIONS = (
    "repositories",
    "commits",
    "pull_requests",
    "issues",
    "debug_sessions",
    "logs",
    "sync_jobs",
)


class DocumentStore(ABC):
    """Abstract async repository metadata and development-history store."""

    @abstractmethod
    async def init_indexes(self) -> None: ...

    @abstractmethod
    async def upsert_one(self, collection: str, doc_id: str, data: dict[str, Any]) -> dict[str, Any]: ...

    @abstractmethod
    async def get_one(self, collection: str, doc_id: str) -> Optional[dict[str, Any]]: ...

    @abstractmethod
    async def find(
        self,
        collection: str,
        filters: Optional[dict[str, Any]] = None,
        sort_by: Optional[str] = None,
        descending: bool = True,
        limit: int = 100,
    ) -> list[dict[str, Any]]: ...

    @abstractmethod
    async def delete_one(self, collection: str, doc_id: str) -> bool: ...

    @abstractmethod
    async def delete_many(self, collection: str, filters: dict[str, Any]) -> int: ...

    @abstractmethod
    async def count(self, collection: str, filters: Optional[dict[str, Any]] = None) -> int: ...


def _matches_filter(doc: dict[str, Any], filters: dict[str, Any]) -> bool:
    for key, expected in filters.items():
        value = doc.get(key)
        if isinstance(expected, dict):
            if "$in" in expected and value not in expected["$in"]:
                return False
        elif value != expected:
            return False
    return True


class InMemoryDocumentStore(DocumentStore):
    """Thread-safe/async-safe in-memory document store mirroring MongoDB collections."""

    def __init__(self) -> None:
        self._data: dict[str, dict[str, dict[str, Any]]] = {name: {} for name in COLLECTIONS}

    async def init_indexes(self) -> None:
        return None

    async def upsert_one(self, collection: str, doc_id: str, data: dict[str, Any]) -> dict[str, Any]:
        bucket = self._data.setdefault(collection, {})
        record = dict(data)
        record["_id"] = doc_id
        record.setdefault("id", doc_id)
        bucket[doc_id] = record
        return dict(record)

    async def get_one(self, collection: str, doc_id: str) -> Optional[dict[str, Any]]:
        record = self._data.get(collection, {}).get(doc_id)
        return dict(record) if record is not None else None

    async def find(
        self,
        collection: str,
        filters: Optional[dict[str, Any]] = None,
        sort_by: Optional[str] = None,
        descending: bool = True,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        items = list(self._data.get(collection, {}).values())
        if filters:
            items = [d for d in items if _matches_filter(d, filters)]
        if sort_by:
            def _sort_key(item: dict[str, Any]) -> Any:
                val = item.get(sort_by)
                if val is None:
                    return ""
                if isinstance(val, datetime):
                    return val.isoformat()
                return val

            items.sort(key=_sort_key, reverse=descending)
        return [dict(item) for item in items[:limit]]

    async def delete_one(self, collection: str, doc_id: str) -> bool:
        bucket = self._data.get(collection, {})
        if doc_id in bucket:
            del bucket[doc_id]
            return True
        return False

    async def delete_many(self, collection: str, filters: dict[str, Any]) -> int:
        bucket = self._data.get(collection, {})
        to_delete = [k for k, v in bucket.items() if _matches_filter(v, filters)]
        for k in to_delete:
            del bucket[k]
        return len(to_delete)

    async def count(self, collection: str, filters: Optional[dict[str, Any]] = None) -> int:
        items = self._data.get(collection, {}).values()
        if not filters:
            return len(items)
        return sum(1 for d in items if _matches_filter(d, filters))


class MongoDocumentStore(DocumentStore):
    """MongoDB document store backed by Motor."""

    def __init__(self, uri: str, database: str) -> None:
        self._client: AsyncIOMotorClient = AsyncIOMotorClient(uri)
        self._db: AsyncIOMotorDatabase = self._client[database]

    async def init_indexes(self) -> None:
        await self._db["commits"].create_index(
            [("repository_id", ASCENDING), ("sha", ASCENDING)], unique=True
        )
        await self._db["pull_requests"].create_index(
            [("repository_id", ASCENDING), ("number", ASCENDING)], unique=True
        )
        await self._db["issues"].create_index(
            [("repository_id", ASCENDING), ("number", ASCENDING)], unique=True
        )
        await self._db["debug_sessions"].create_index(
            [("repository_id", ASCENDING), ("created_at", DESCENDING)]
        )
        await self._db["logs"].create_index([("session_id", ASCENDING)])
        await self._db["sync_jobs"].create_index(
            [("repository_id", ASCENDING), ("created_at", DESCENDING)]
        )

    async def upsert_one(self, collection: str, doc_id: str, data: dict[str, Any]) -> dict[str, Any]:
        payload = dict(data)
        payload["_id"] = doc_id
        payload.setdefault("id", doc_id)
        await self._db[collection].replace_one({"_id": doc_id}, payload, upsert=True)
        return payload

    async def get_one(self, collection: str, doc_id: str) -> Optional[dict[str, Any]]:
        doc = await self._db[collection].find_one({"_id": doc_id})
        if doc is None:
            return None
        doc.setdefault("id", str(doc["_id"]))
        return doc

    async def find(
        self,
        collection: str,
        filters: Optional[dict[str, Any]] = None,
        sort_by: Optional[str] = None,
        descending: bool = True,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        cursor = self._db[collection].find(filters or {})
        if sort_by:
            cursor = cursor.sort(sort_by, DESCENDING if descending else ASCENDING)
        cursor = cursor.limit(limit)
        docs = await cursor.to_list(length=limit)
        for doc in docs:
            doc.setdefault("id", str(doc["_id"]))
        return docs

    async def delete_one(self, collection: str, doc_id: str) -> bool:
        res = await self._db[collection].delete_one({"_id": doc_id})
        return res.deleted_count > 0

    async def delete_many(self, collection: str, filters: dict[str, Any]) -> int:
        res = await self._db[collection].delete_many(filters)
        return int(res.deleted_count)

    async def count(self, collection: str, filters: Optional[dict[str, Any]] = None) -> int:
        return int(await self._db[collection].count_documents(filters or {}))


_store_instance: Optional[DocumentStore] = None


def get_document_store(settings: Optional[Settings] = None) -> DocumentStore:
    global _store_instance
    cfg = settings or get_settings()
    if _store_instance is None:
        if cfg.storage_backend == "mongodb":
            logger.info("Initializing MongoDB document store at %s", cfg.mongodb_database)
            _store_instance = MongoDocumentStore(cfg.mongodb_uri, cfg.mongodb_database)
        else:
            logger.info("Initializing in-memory document store")
            _store_instance = InMemoryDocumentStore()
    return _store_instance


def reset_document_store(store: Optional[DocumentStore] = None) -> None:
    """Override or reset singleton store (useful in tests)."""
    global _store_instance
    _store_instance = store
