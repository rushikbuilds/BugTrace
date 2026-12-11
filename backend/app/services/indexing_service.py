"""Background repository indexing and synchronization service."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from app.core.config import Settings, get_settings
from app.ingestion.embedding_service import EmbeddingService
from app.ingestion.indexer import RepositoryIndexer
from app.integrations.github.client import GitHubClient
from app.integrations.mongodb.store import DocumentStore
from app.integrations.qdrant.vector_store import QdrantVectorStore
from app.models.domain import IndexStatus, RepositoryRecord
from app.services.event_bus import EventBus

logger = logging.getLogger(__name__)


class IndexingService:
    def __init__(
        self,
        doc_store: DocumentStore,
        vector_store: QdrantVectorStore,
        embedding_service: EmbeddingService,
        event_bus: EventBus,
        settings: Optional[Settings] = None,
    ) -> None:
        self.doc_store = doc_store
        self.vector_store = vector_store
        self.embedding_service = embedding_service
        self.event_bus = event_bus
        self.settings = settings or get_settings()
        self.indexer = RepositoryIndexer(
            doc_store=doc_store,
            vector_store=vector_store,
            embedding_service=embedding_service,
            github_client=GitHubClient(self.settings),
            settings=self.settings,
        )
        self._active_tasks: dict[str, asyncio.Task[None]] = {}

    async def run_indexing(self, repo_id: str, incremental: bool = True) -> RepositoryRecord:
        doc = await self.doc_store.get_one("repositories", repo_id)
        if not doc:
            raise ValueError(f"Repository '{repo_id}' not found.")
        repo = RepositoryRecord.model_validate(doc)

        async def _on_status(status: IndexStatus, progress: float, message: str) -> None:
            evt_name = "index_progress"
            if status == IndexStatus.READY:
                evt_name = "index_completed"
            elif status == IndexStatus.FAILED:
                evt_name = "index_failed"
            await self.event_bus.publish(
                f"index:{repo_id}",
                {
                    "event": evt_name,
                    "repository_id": repo_id,
                    "status": status.value,
                    "progress": progress,
                    "message": message,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                },
            )

        return await self.indexer.index_repository(
            repo, incremental=incremental, callback=_on_status
        )

    def schedule_indexing(self, repo_id: str, incremental: bool = True) -> str:
        job_id = f"job_{uuid.uuid4().hex[:10]}"
        if self.settings.use_celery:
            try:
                from app.workers.tasks import index_repository_task

                index_repository_task.delay(repo_id, incremental)
                return job_id
            except Exception as exc:
                logger.warning("Celery dispatch failed (%s); falling back to asyncio task.", exc)

        async def _runner() -> None:
            try:
                await self.run_indexing(repo_id, incremental=incremental)
            except Exception as exc:
                logger.exception("Background indexing failed for %s: %s", repo_id, exc)

        task = asyncio.create_task(_runner())
        self._active_tasks[repo_id] = task
        return job_id

    async def sync_repository(self, repo_id: str) -> RepositoryRecord:
        return await self.run_indexing(repo_id, incremental=True)
