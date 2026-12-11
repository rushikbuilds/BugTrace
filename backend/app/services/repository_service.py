"""Repository registration, browsing, search, and cleanup service."""

from __future__ import annotations

import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.core.config import Settings, get_settings
from app.core.security import (
    SecurityError,
    resolve_safe_repo_path,
    validate_local_repo_path,
    validate_remote_git_url,
)
from app.ingestion.embedding_service import EmbeddingService
from app.ingestion.git_cloner import get_head_info, is_git_repository
from app.ingestion.language_detector import detect_language
from app.ingestion.repository_scanner import is_secret_file
from app.integrations.mongodb.store import DocumentStore
from app.integrations.qdrant.vector_store import QdrantVectorStore
from app.models.domain import IndexStatus, RepositoryRecord
from app.schemas.repository import RegisterRepositoryRequest


class RepositoryService:
    def __init__(
        self,
        doc_store: DocumentStore,
        vector_store: QdrantVectorStore,
        embedding_service: EmbeddingService,
        settings: Optional[Settings] = None,
    ) -> None:
        self.doc_store = doc_store
        self.vector_store = vector_store
        self.embedding_service = embedding_service
        self.settings = settings or get_settings()

    async def register_repository(self, req: RegisterRepositoryRequest) -> RepositoryRecord:
        repo_id = f"repo_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)

        if req.source_type == "local":
            if not req.local_path:
                raise ValueError("local_path is required when source_type='local'.")
            local_dir = validate_local_repo_path(req.local_path, self.settings)
            commit_sha, branch = get_head_info(local_dir)
            name = (req.name or local_dir.name).strip()
            record = RepositoryRecord(
                id=repo_id,
                name=name,
                source_type="local",
                local_path=str(local_dir),
                default_branch=branch,
                indexed_commit=commit_sha or None,
                index_status=IndexStatus.REGISTERED,
                index_message="Local repository registered"
                + ("" if is_git_repository(local_dir) else " (no .git history detected)"),
                created_at=now,
                updated_at=now,
            )
        else:
            if not req.url:
                raise ValueError("url is required when source_type='remote'.")
            clone_url, owner, repo_name = validate_remote_git_url(req.url)
            workspace_dir = (self.settings.workspace_path / repo_id).resolve()
            name = (req.name or f"{owner}/{repo_name}").strip()
            record = RepositoryRecord(
                id=repo_id,
                name=name,
                source_type="remote",
                url=f"https://github.com/{owner}/{repo_name}",
                owner=owner,
                repo_name=repo_name,
                local_path=str(workspace_dir),
                default_branch="main",
                index_status=IndexStatus.REGISTERED,
                index_message=f"Remote repository {clone_url} registered",
                created_at=now,
                updated_at=now,
            )

        await self.doc_store.upsert_one("repositories", record.id, record.model_dump(mode="json"))
        return record

    async def list_repositories(self) -> list[RepositoryRecord]:
        docs = await self.doc_store.find("repositories", sort_by="created_at", descending=True, limit=200)
        return [RepositoryRecord.model_validate(d) for d in docs]

    async def get_repository(self, repo_id: str) -> Optional[RepositoryRecord]:
        doc = await self.doc_store.get_one("repositories", repo_id)
        return RepositoryRecord.model_validate(doc) if doc else None

    async def delete_repository(self, repo_id: str) -> bool:
        repo = await self.get_repository(repo_id)
        if not repo:
            return False

        # Clean up Qdrant points
        try:
            self.vector_store.delete_repository_chunks(repo_id)
        except Exception:
            pass

        # Clean up MongoDB artifacts
        for coll in ("commits", "pull_requests", "issues", "debug_sessions", "sync_jobs"):
            await self.doc_store.delete_many(coll, {"repository_id": repo_id})

        # Clean up cloned remote workspace only (never delete user's local repo!)
        if repo.source_type == "remote":
            workspace_dir = Path(repo.local_path).resolve()
            if workspace_dir.exists() and str(workspace_dir).startswith(str(self.settings.workspace_path)):
                shutil.rmtree(workspace_dir, ignore_errors=True)

        return await self.doc_store.delete_one("repositories", repo_id)

    async def read_file(
        self,
        repo: RepositoryRecord,
        file_path: str,
        start_line: int = 1,
        end_line: Optional[int] = None,
    ) -> dict[str, Any]:
        target = resolve_safe_repo_path(Path(repo.local_path), file_path)
        if not target.exists() or not target.is_file():
            raise FileNotFoundError(f"File not found: {file_path}")
        if is_secret_file(target.name):
            raise SecurityError("Reading credential/secret files is prohibited.")
        text = target.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        total = len(lines)
        start = min(max(1, start_line), max(1, total))
        end = min(total, end_line) if end_line is not None else min(total, start + 499)
        content = "\n".join(lines[start - 1 : end]) if total > 0 else ""
        return {
            "repository_id": repo.id,
            "file_path": file_path,
            "language": detect_language(target),
            "total_lines": total,
            "start_line": start,
            "end_line": end,
            "content": content,
        }

    async def search_chunks(
        self,
        repo: RepositoryRecord,
        query: str,
        mode: str = "hybrid",
        language: Optional[str] = None,
        symbol_type: Optional[str] = None,
        file_path: Optional[str] = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        if mode == "keyword":
            return self.vector_store.keyword_search(
                repository_id=repo.id,
                query=query,
                limit=limit,
                language=language,
                symbol_type=symbol_type,
                file_path=file_path,
            )
        vec = await self.embedding_service.embed_query(query)
        if mode == "semantic":
            return self.vector_store.semantic_search(
                repository_id=repo.id,
                query_vector=vec,
                limit=limit,
                language=language,
                symbol_type=symbol_type,
                file_path=file_path,
            )
        return self.vector_store.hybrid_search(
            repository_id=repo.id,
            query=query,
            query_vector=vec,
            limit=limit,
            language=language,
            symbol_type=symbol_type,
            file_path=file_path,
        )
