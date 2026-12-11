"""Core domain enums and internal models matching the engineering specification."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class IndexStatus(str, Enum):
    REGISTERED = "REGISTERED"
    CLONING = "CLONING"
    SCANNING = "SCANNING"
    PARSING = "PARSING"
    EMBEDDING = "EMBEDDING"
    SYNCING_GITHUB = "SYNCING_GITHUB"
    VALIDATING = "VALIDATING"
    READY = "READY"
    FAILED = "FAILED"


class SessionStatus(str, Enum):
    CREATED = "created"
    RUNNING = "running"
    COMPLETED = "completed"
    INCONCLUSIVE = "inconclusive"
    FAILED = "failed"


class SSEEventType(str, Enum):
    SESSION_STARTED = "session_started"
    QUERY_UNDERSTOOD = "query_understood"
    INVESTIGATION_PLANNED = "investigation_planned"
    AGENT_STARTED = "agent_started"
    AGENT_PROGRESS = "agent_progress"
    TOOL_EXECUTED = "tool_executed"
    AGENT_COMPLETED = "agent_completed"
    EVIDENCE_AGGREGATED = "evidence_aggregated"
    SYNTHESIS_STARTED = "synthesis_started"
    REPORT_COMPLETED = "report_completed"
    SESSION_FAILED = "session_failed"


class CodeChunk(BaseModel):
    chunk_id: str
    repository_id: str
    file_path: str
    language: str
    symbol_name: str = ""
    symbol_type: str = "block"
    start_line: int
    end_line: int
    parent_symbol: Optional[str] = None
    imports: list[str] = Field(default_factory=list)
    signature: Optional[str] = None
    docstring: Optional[str] = None
    referenced_symbols: list[str] = Field(default_factory=list)
    content: str
    content_hash: str
    commit_sha: str = ""


class RepositoryStructure(BaseModel):
    languages: dict[str, int] = Field(default_factory=dict)
    frameworks: list[str] = Field(default_factory=list)
    package_managers: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    entry_points: list[str] = Field(default_factory=list)
    source_directories: list[str] = Field(default_factory=list)
    test_directories: list[str] = Field(default_factory=list)
    config_files: list[str] = Field(default_factory=list)
    build_scripts: list[str] = Field(default_factory=list)
    api_routes: list[str] = Field(default_factory=list)
    db_models: list[str] = Field(default_factory=list)
    documentation_files: list[str] = Field(default_factory=list)
    tree: dict[str, Any] = Field(default_factory=dict)
    overview: str = ""


class RepositoryRecord(BaseModel):
    id: str
    name: str
    source_type: str  # "local" | "remote"
    url: Optional[str] = None
    owner: Optional[str] = None
    repo_name: Optional[str] = None
    local_path: str
    default_branch: str = "main"
    indexed_commit: Optional[str] = None
    index_status: IndexStatus = IndexStatus.REGISTERED
    index_message: str = "Repository registered"
    index_progress: float = 0.0
    file_count: int = 0
    chunk_count: int = 0
    commit_count: int = 0
    pr_count: int = 0
    issue_count: int = 0
    file_hashes: dict[str, str] = Field(default_factory=dict)
    structure: RepositoryStructure = Field(default_factory=RepositoryStructure)
    last_synced_at: Optional[datetime] = None
    error_message: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class CommitRecord(BaseModel):
    id: str
    repository_id: str
    sha: str
    short_sha: str
    message: str
    author_name: str
    author_email: str = ""
    timestamp: datetime
    changed_files: list[str] = Field(default_factory=list)
    insertions: int = 0
    deletions: int = 0
    parents: list[str] = Field(default_factory=list)
    diff_summary: str = ""


class PullRequestRecord(BaseModel):
    id: str
    repository_id: str
    number: int
    title: str
    description: str = ""
    author: str = ""
    state: str = "open"
    base_branch: str = ""
    head_branch: str = ""
    changed_files: list[str] = Field(default_factory=list)
    patch_summary: str = ""
    review_comments: list[dict[str, Any]] = Field(default_factory=list)
    comments: list[dict[str, Any]] = Field(default_factory=list)
    merged_commit_sha: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class IssueRecord(BaseModel):
    id: str
    repository_id: str
    number: int
    title: str
    description: str = ""
    labels: list[str] = Field(default_factory=list)
    state: str = "open"
    author: str = ""
    assignees: list[str] = Field(default_factory=list)
    linked_prs: list[int] = Field(default_factory=list)
    comments: list[dict[str, Any]] = Field(default_factory=list)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class LogEntry(BaseModel):
    id: str
    session_id: str
    filename: str = "pasted.log"
    content: str
    parsed_summary: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=utc_now)


class EvidenceItem(BaseModel):
    type: str  # "source_code" | "log" | "commit" | "pull_request" | "issue" | "documentation"
    file: Optional[str] = None
    start_line: Optional[int] = None
    end_line: Optional[int] = None
    reference: Optional[str] = None
    sha: Optional[str] = None
    number: Optional[int] = None
    description: str = ""
    agent: str = ""
    is_direct: bool = True


class AgentFinding(BaseModel):
    agent: str
    finding: str
    evidence: list[EvidenceItem] = Field(default_factory=list)
    reasoning: str = ""
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    observations: list[str] = Field(default_factory=list)
    hypotheses: list[str] = Field(default_factory=list)
    tool_calls_used: int = 0
    error: Optional[str] = None


class RootCauseReport(BaseModel):
    status: str = "conclusive"  # "conclusive" | "inconclusive"
    problem_summary: str
    root_cause: dict[str, Any]
    failure_mechanism: list[str] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    contributing_factors: list[str] = Field(default_factory=list)
    suggested_fix: dict[str, Any] = Field(default_factory=dict)
    verification: list[str] = Field(default_factory=list)
    confidence_assessment: dict[str, Any] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
    indexed_commit: Optional[str] = None
    token_usage: dict[str, int] = Field(default_factory=dict)


class DebugSessionRecord(BaseModel):
    id: str
    repository_id: str
    query: str
    status: SessionStatus = SessionStatus.CREATED
    log_ids: list[str] = Field(default_factory=list)
    investigation_options: dict[str, Any] = Field(default_factory=dict)
    events: list[dict[str, Any]] = Field(default_factory=list)
    agent_findings: dict[str, Any] = Field(default_factory=dict)
    final_report: Optional[dict[str, Any]] = None
    token_usage: dict[str, int] = Field(default_factory=dict)
    error_message: Optional[str] = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)
