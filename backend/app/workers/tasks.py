"""Celery tasks for asynchronous repository indexing."""

from __future__ import annotations

import asyncio

from app.core.config import get_settings
from app.ingestion.embedding_service import EmbeddingService
from app.integrations.mongodb.store import get_document_store
from app.integrations.qdrant.vector_store import get_vector_store
from app.services.event_bus import get_event_bus
from app.services.indexing_service import IndexingService
from app.workers.celery_app import celery_app


@celery_app.task(name="rcd.index_repository")
def index_repository_task(repo_id: str, incremental: bool = True) -> dict[str, str]:
    settings = get_settings()
    service = IndexingService(
        doc_store=get_document_store(settings),
        vector_store=get_vector_store(settings),
        embedding_service=EmbeddingService(settings),
        event_bus=get_event_bus(),
        settings=settings,
    )
    repo = asyncio.run(service.run_indexing(repo_id, incremental=incremental))
    return {"repository_id": repo.id, "status": repo.index_status.value}
