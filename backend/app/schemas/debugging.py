"""API schemas for debugging sessions, log uploads, and root cause reports."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from app.models.domain import SessionStatus


class InvestigationOptions(BaseModel):
    include_git_history: bool = True
    include_github_data: bool = True
    include_documentation: bool = True
    max_iterations: Optional[int] = Field(default=None, ge=1, le=10)


class CreateDebugSessionRequest(BaseModel):
    repository_id: str
    query: str = Field(..., min_length=3, max_length=4000)
    log_ids: list[str] = Field(default_factory=list)
    inline_log_text: Optional[str] = Field(default=None, max_length=500_000)
    investigation_options: InvestigationOptions = Field(default_factory=InvestigationOptions)


class StartDebugSessionResponse(BaseModel):
    session_id: str
    status: str
    message: str


class UploadLogTextRequest(BaseModel):
    filename: str = "diagnostic.log"
    content: str = Field(..., min_length=1, max_length=2_000_000)


class LogUploadResponse(BaseModel):
    log_id: str
    session_id: str
    filename: str
    parsed_summary: dict[str, Any]


class DebugSessionResponse(BaseModel):
    id: str
    repository_id: str
    query: str
    status: SessionStatus
    log_ids: list[str]
    investigation_options: dict[str, Any]
    events: list[dict[str, Any]]
    agent_findings: dict[str, Any]
    final_report: Optional[dict[str, Any]] = None
    token_usage: dict[str, int]
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime
