"""Repository indexing pipeline with full and incremental indexing."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable, Optional

from app.core.config import Settings, get_settings
from app.ingestion.chunker import chunk_source_file
from app.ingestion.embedding_service import EmbeddingService
from app.ingestion.git_cloner import (
    clone_remote_repository,
    extract_commit_history,
    get_head_info,
)
from app.ingestion.repository_scanner import scan_repository
from app.integrations.github.client import GitHubClient
from app.integrations.mongodb.store import DocumentStore
from app.integrations.qdrant.vector_store import QdrantVectorStore
from app.models.domain import CodeChunk, IndexStatus, RepositoryRecord

logger = logging.getLogger(__name__)

StatusCallback = Callable[[IndexStatus, float, str], Awaitable[None]]


class RepositoryIndexer:
    """Orchestrates cloning/scanning, AST chunking, embedding, Qdrant upsert, Git, and GitHub sync."""

    def __init__(
        self,
        doc_store: DocumentStore,
        vector_store: QdrantVectorStore,
        embedding_service: EmbeddingService,
        github_client: Optional[GitHubClient] = None,
        settings: Optional[Settings] = None,
    ) -> None:
        self.doc_store = doc_store
        self.vector_store = vector_store
        self.embedding_service = embedding_service
        self.settings = settings or get_settings()
        self.github_client = github_client or GitHubClient(self.settings)

    async def _update_status(
        self,
        repo: RepositoryRecord,
        status: IndexStatus,
        progress: float,
        message: str,
        callback: Optional[StatusCallback] = None,
    ) -> None:
        repo.index_status = status
        repo.index_progress = progress
        repo.index_message = message
        repo.updated_at = datetime.now(timezone.utc)
        await self.doc_store.upsert_one("repositories", repo.id, repo.model_dump(mode="json"))
        if callback:
            await callback(status, progress, message)

    async def index_repository(
        self,
        repo: RepositoryRecord,
        incremental: bool = True,
        sync_github: bool = True,
        callback: Optional[StatusCallback] = None,
    ) -> RepositoryRecord:
        try:
            repo_path = Path(repo.local_path)
            if repo.source_type == "remote" and repo.url:
                await self._update_status(
                    repo, IndexStatus.CLONING, 0.1, "Cloning remote GitHub repository", callback
                )
                commit_sha, branch = clone_remote_repository(repo.url, repo_path, self.settings)
            else:
                commit_sha, branch = get_head_info(repo_path)

            repo.default_branch = branch or repo.default_branch

            await self._update_status(
                repo, IndexStatus.SCANNING, 0.25, "Scanning repository files and structure", callback
            )
            scanned_files, structure = scan_repository(
                repo_path,
                max_file_size_bytes=self.settings.max_file_size_bytes,
                max_files=self.settings.max_repo_files,
            )
            repo.structure = structure
            repo.file_count = len(scanned_files)

            new_hashes = {f.relative_path: f.content_hash for f in scanned_files}
            old_hashes = repo.file_hashes if incremental else {}

            if incremental and old_hashes:
                deleted_files = set(old_hashes.keys()) - set(new_hashes.keys())
                changed_files = [
                    f for f in scanned_files if old_hashes.get(f.relative_path) != f.content_hash
                ]
                for rel_path in deleted_files | {f.relative_path for f in changed_files}:
                    self.vector_store.delete_file_chunks(repo.id, rel_path)
            else:
                self.vector_store.delete_repository_chunks(repo.id)
                changed_files = scanned_files

            await self._update_status(
                repo,
                IndexStatus.PARSING,
                0.45,
                f"Parsing ASTs for {len(changed_files)} file(s)",
                callback,
            )
            chunks: list[CodeChunk] = []
            for f in changed_files:
                file_chunks = chunk_source_file(
                    repository_id=repo.id,
                    file_path=f.relative_path,
                    language=f.language,
                    content=f.content,
                    commit_sha=commit_sha,
                )
                chunks.extend(file_chunks)

            await self._update_status(
                repo,
                IndexStatus.EMBEDDING,
                0.65,
                f"Generating embeddings for {len(chunks)} code chunk(s)",
                callback,
            )
            if chunks:
                texts = [self.embedding_service.format_chunk_for_embedding(c) for c in chunks]
                vectors = await self.embedding_service.embed_texts(texts)
                self.vector_store.upsert_chunks(chunks, vectors)

            repo.file_hashes = new_hashes
            total_chunks = len(self.vector_store.scroll_chunks(repo.id, limit=5000))
            repo.chunk_count = total_chunks
            repo.indexed_commit = commit_sha or repo.indexed_commit

            # Extract Git commit history
            commits = extract_commit_history(repo.id, repo_path, max_commits=100)
            for c in commits:
                await self.doc_store.upsert_one("commits", c.id, c.model_dump(mode="json"))
            repo.commit_count = await self.doc_store.count("commits", {"repository_id": repo.id})

            # Sync GitHub PRs and issues if remote GitHub repository
            if sync_github and repo.source_type == "remote" and repo.owner and repo.repo_name:
                await self._update_status(
                    repo,
                    IndexStatus.SYNCING_GITHUB,
                    0.82,
                    "Synchronizing GitHub pull requests and issues",
                    callback,
                )
                await self.sync_github_artifacts(repo)

            await self._update_status(
                repo, IndexStatus.VALIDATING, 0.95, "Validating repository index", callback
            )
            repo.error_message = None
            await self._update_status(
                repo, IndexStatus.READY, 1.0, "Repository index ready", callback
            )
            return repo
        except Exception as exc:
            logger.exception("Repository indexing failed for %s", repo.id)
            repo.error_message = str(exc)
            await self._update_status(
                repo, IndexStatus.FAILED, repo.index_progress, f"Indexing failed: {exc}", callback
            )
            return repo

    async def sync_github_artifacts(self, repo: RepositoryRecord) -> tuple[int, int]:
        if not (repo.owner and repo.repo_name):
            return 0, 0
        try:
            prs = await self.github_client.sync_pull_requests(
                repo.id,
                repo.owner,
                repo.repo_name,
                max_items=min(self.settings.github_sync_limit, 50),
            )
            for pr in prs:
                await self.doc_store.upsert_one("pull_requests", pr.id, pr.model_dump(mode="json"))

            issues = await self.github_client.sync_issues(
                repo.id,
                repo.owner,
                repo.repo_name,
                since=repo.last_synced_at,
                max_items=min(self.settings.github_sync_limit, 50),
            )
            for issue in issues:
                await self.doc_store.upsert_one("issues", issue.id, issue.model_dump(mode="json"))

            repo.pr_count = await self.doc_store.count("pull_requests", {"repository_id": repo.id})
            repo.issue_count = await self.doc_store.count("issues", {"repository_id": repo.id})
            repo.last_synced_at = datetime.now(timezone.utc)
            await self.doc_store.upsert_one("repositories", repo.id, repo.model_dump(mode="json"))
            return len(prs), len(issues)
        except Exception as exc:
            logger.warning("GitHub sync partial/failed for %s: %s", repo.id, exc)
            return 0, 0
