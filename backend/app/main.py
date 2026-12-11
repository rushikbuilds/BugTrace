"""FastAPI application entrypoint for the AI Repository Root Cause Analyzer."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import debugging, repositories, sessions
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.integrations.mongodb.store import get_document_store


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(
        level=settings.log_level,
        secrets_to_mask=[settings.xai_api_key, settings.github_token, settings.api_auth_token],
    )
    store = get_document_store(settings)
    await store.init_indexes()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="Automated, evidence-driven multi-agent root cause analysis platform.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(repositories.router, prefix=settings.api_prefix)
    app.include_router(debugging.router, prefix=settings.api_prefix)
    app.include_router(sessions.router, prefix=settings.api_prefix)

    @app.get("/health", tags=["health"])
    async def health_check() -> dict[str, str]:
        return {"status": "ok", "service": settings.app_name}

    return app


app = create_app()
