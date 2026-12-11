"""Shared FastAPI dependency providers."""

from __future__ import annotations

from functools import lru_cache

from app.core.config import get_settings
from app.ingestion.embedding_service import EmbeddingService
from app.integrations.grok.client import GrokLLMService
from app.integrations.mongodb.store import get_document_store
from app.integrations.qdrant.vector_store import get_vector_store
from app.services.debugging_service import DebuggingService
from app.services.event_bus import get_event_bus
from app.services.indexing_service import IndexingService
from app.services.report_service import ReportService
from app.services.repository_service import RepositoryService


@lru_cache(maxsize=1)
def get_embedding_service() -> EmbeddingService:
    return EmbeddingService(get_settings())


@lru_cache(maxsize=1)
def get_llm_service() -> GrokLLMService:
    return GrokLLMService(get_settings())


def get_repository_service() -> RepositoryService:
    settings = get_settings()
    return RepositoryService(
        doc_store=get_document_store(settings),
        vector_store=get_vector_store(settings),
        embedding_service=get_embedding_service(),
        settings=settings,
    )


def get_indexing_service() -> IndexingService:
    settings = get_settings()
    return IndexingService(
        doc_store=get_document_store(settings),
        vector_store=get_vector_store(settings),
        embedding_service=get_embedding_service(),
        event_bus=get_event_bus(),
        settings=settings,
    )


def get_debugging_service() -> DebuggingService:
    settings = get_settings()
    return DebuggingService(
        doc_store=get_document_store(settings),
        vector_store=get_vector_store(settings),
        embedding_service=get_embedding_service(),
        llm_service=get_llm_service(),
        event_bus=get_event_bus(),
        settings=settings,
    )


def get_report_service() -> ReportService:
    return ReportService(get_document_store(get_settings()))
