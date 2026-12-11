"""Repository registration, indexing, browsing, and search endpoints."""

from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sse_starlette.sse import EventSourceResponse

from app.api.deps import get_indexing_service, get_repository_service
from app.core.config import get_settings
from app.core.security import SecurityError, verify_api_auth
from app.integrations.mongodb.store import get_document_store
from app.models.domain import IndexStatus
from app.schemas.repository import (
    FileContentResponse,
    IndexStatusResponse,
    IndexTriggerResponse,
    RegisterRepositoryRequest,
    RepositoryResponse,
    SearchChunksRequest,
    SearchChunksResponse,
)
from app.services.event_bus import get_event_bus
from app.services.indexing_service import IndexingService
from app.services.repository_service import RepositoryService

router = APIRouter(prefix="/repositories", tags=["repositories"], dependencies=[Depends(verify_api_auth)])


@router.post("", response_model=RepositoryResponse, status_code=status.HTTP_201_CREATED)
async def register_repository(
    req: RegisterRepositoryRequest,
    repo_service: RepositoryService = Depends(get_repository_service),
    indexing_service: IndexingService = Depends(get_indexing_service),
) -> RepositoryResponse:
    try:
        record = await repo_service.register_repository(req)
    except (SecurityError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if req.auto_index:
        indexing_service.schedule_indexing(record.id, incremental=False)
    return RepositoryResponse.model_validate(record.model_dump())


@router.get("", response_model=list[RepositoryResponse])
async def list_repositories(
    repo_service: RepositoryService = Depends(get_repository_service),
) -> list[RepositoryResponse]:
    repos = await repo_service.list_repositories()
    return [RepositoryResponse.model_validate(r.model_dump()) for r in repos]


@router.get("/{repo_id}", response_model=RepositoryResponse)
async def get_repository(
    repo_id: str,
    repo_service: RepositoryService = Depends(get_repository_service),
) -> RepositoryResponse:
    repo = await repo_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    return RepositoryResponse.model_validate(repo.model_dump())


@router.delete("/{repo_id}", status_code=status.HTTP_200_OK)
async def delete_repository(
    repo_id: str,
    repo_service: RepositoryService = Depends(get_repository_service),
) -> dict[str, Any]:
    deleted = await repo_service.delete_repository(repo_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Repository not found")
    return {"deleted": True, "repository_id": repo_id}


@router.post("/{repo_id}/index", response_model=IndexTriggerResponse, status_code=status.HTTP_202_ACCEPTED)
async def start_indexing(
    repo_id: str,
    incremental: bool = Query(default=True),
    repo_service: RepositoryService = Depends(get_repository_service),
    indexing_service: IndexingService = Depends(get_indexing_service),
) -> IndexTriggerResponse:
    repo = await repo_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    job_id = indexing_service.schedule_indexing(repo_id, incremental=incremental)
    return IndexTriggerResponse(
        repository_id=repo_id,
        job_id=job_id,
        status=repo.index_status,
        message="Repository indexing job scheduled",
    )


@router.get("/{repo_id}/index-status", response_model=IndexStatusResponse)
async def get_index_status(
    repo_id: str,
    repo_service: RepositoryService = Depends(get_repository_service),
) -> IndexStatusResponse:
    repo = await repo_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    return IndexStatusResponse(
        repository_id=repo.id,
        index_status=repo.index_status,
        index_progress=repo.index_progress,
        index_message=repo.index_message,
        indexed_commit=repo.indexed_commit,
        file_count=repo.file_count,
        chunk_count=repo.chunk_count,
        error_message=repo.error_message,
    )


@router.get("/{repo_id}/index-stream")
async def stream_index_status(
    repo_id: str,
    repo_service: RepositoryService = Depends(get_repository_service),
) -> EventSourceResponse:
    repo = await repo_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")

    event_bus = get_event_bus()

    async def event_generator():
        initial = {
            "event": "index_progress",
            "repository_id": repo.id,
            "status": repo.index_status.value,
            "progress": repo.index_progress,
            "message": repo.index_message,
        }
        yield {"event": "index_progress", "data": json.dumps(initial)}
        if repo.index_status in {IndexStatus.READY, IndexStatus.FAILED}:
            return
        async for evt in event_bus.subscribe(f"index:{repo_id}"):
            yield {"event": evt.get("event", "index_progress"), "data": json.dumps(evt)}

    return EventSourceResponse(event_generator())


@router.post("/{repo_id}/sync", response_model=RepositoryResponse)
async def sync_repository(
    repo_id: str,
    repo_service: RepositoryService = Depends(get_repository_service),
    indexing_service: IndexingService = Depends(get_indexing_service),
) -> RepositoryResponse:
    repo = await repo_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    updated = await indexing_service.sync_repository(repo_id)
    return RepositoryResponse.model_validate(updated.model_dump())


@router.get("/{repo_id}/commits")
async def list_repo_commits(
    repo_id: str,
    limit: int = Query(default=30, ge=1, le=100),
    repo_service: RepositoryService = Depends(get_repository_service),
) -> list[dict[str, Any]]:
    repo = await repo_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    store = get_document_store(get_settings())
    return await store.find(
        "commits", filters={"repository_id": repo_id}, sort_by="timestamp", descending=True, limit=limit
    )


@router.get("/{repo_id}/pull-requests")
async def list_repo_pull_requests(
    repo_id: str,
    limit: int = Query(default=30, ge=1, le=100),
    repo_service: RepositoryService = Depends(get_repository_service),
) -> list[dict[str, Any]]:
    repo = await repo_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    store = get_document_store(get_settings())
    return await store.find(
        "pull_requests", filters={"repository_id": repo_id}, sort_by="number", descending=True, limit=limit
    )


@router.get("/{repo_id}/issues")
async def list_repo_issues(
    repo_id: str,
    limit: int = Query(default=30, ge=1, le=100),
    repo_service: RepositoryService = Depends(get_repository_service),
) -> list[dict[str, Any]]:
    repo = await repo_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    store = get_document_store(get_settings())
    return await store.find(
        "issues", filters={"repository_id": repo_id}, sort_by="number", descending=True, limit=limit
    )


@router.get("/{repo_id}/files", response_model=FileContentResponse)
async def read_repo_file(
    repo_id: str,
    path: str = Query(..., min_length=1),
    start_line: int = Query(default=1, ge=1),
    end_line: Optional[int] = Query(default=None, ge=1),
    repo_service: RepositoryService = Depends(get_repository_service),
) -> FileContentResponse:
    repo = await repo_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    try:
        data = await repo_service.read_file(repo, path, start_line=start_line, end_line=end_line)
        return FileContentResponse(**data)
    except SecurityError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{repo_id}/search", response_model=SearchChunksResponse)
async def search_repo_chunks(
    repo_id: str,
    req: SearchChunksRequest,
    repo_service: RepositoryService = Depends(get_repository_service),
) -> SearchChunksResponse:
    repo = await repo_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    results = await repo_service.search_chunks(
        repo=repo,
        query=req.query,
        mode=req.mode,
        language=req.language,
        symbol_type=req.symbol_type,
        file_path=req.file_path,
        limit=req.limit,
    )
    return SearchChunksResponse(
        repository_id=repo_id,
        query=req.query,
        mode=req.mode,
        results=results,
    )


@router.get("/{repo_id}/sessions")
async def list_repo_sessions(
    repo_id: str,
    limit: int = Query(default=25, ge=1, le=100),
    repo_service: RepositoryService = Depends(get_repository_service),
) -> list[dict[str, Any]]:
    repo = await repo_service.get_repository(repo_id)
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found")
    store = get_document_store(get_settings())
    return await store.find(
        "debug_sessions",
        filters={"repository_id": repo_id},
        sort_by="created_at",
        descending=True,
        limit=limit,
    )
