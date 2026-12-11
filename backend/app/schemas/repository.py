"""API schemas for repository management and browsing."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from app.models.domain import IndexStatus, RepositoryStructure


class RegisterRepositoryRequest(BaseModel):
    name: Optional[str] = Field(default=None, max_length=120)
    source_type: Literal["local", "remote"]
    local_path: Optional[str] = None
    url: Optional[str] = None
    auto_index: bool = False


class RepositoryResponse(BaseModel):
    id: str
    name: str
    source_type: str
    url: Optional[str] = None
    owner: Optional[str] = None
    repo_name: Optional[str] = None
    local_path: str
    default_branch: str
    indexed_commit: Optional[str] = None
    index_status: IndexStatus
    index_message: str
    index_progress: float
    file_count: int
    chunk_count: int
    commit_count: int
    pr_count: int
    issue_count: int
    structure: RepositoryStructure
    last_synced_at: Optional[datetime] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class IndexTriggerResponse(BaseModel):
    repository_id: str
    job_id: str
    status: IndexStatus
    message: str


class IndexStatusResponse(BaseModel):
    repository_id: str
    index_status: IndexStatus
    index_progress: float
    index_message: str
    indexed_commit: Optional[str] = None
    file_count: int
    chunk_count: int
    error_message: Optional[str] = None


class FileContentResponse(BaseModel):
    repository_id: str
    file_path: str
    language: str
    total_lines: int
    start_line: int
    end_line: int
    content: str


class SearchChunksRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=1000)
    mode: Literal["hybrid", "semantic", "keyword"] = "hybrid"
    language: Optional[str] = None
    symbol_type: Optional[str] = None
    file_path: Optional[str] = None
    limit: int = Field(default=10, ge=1, le=50)


class SearchChunksResponse(BaseModel):
    repository_id: str
    query: str
    mode: str
    results: list[dict[str, Any]]
