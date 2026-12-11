"""Tests for repository scanning, full & incremental indexing, Qdrant hybrid retrieval, and Git history."""

from pathlib import Path

from git import Repo

from app.ingestion.indexer import RepositoryIndexer
from app.ingestion.repository_scanner import scan_repository
from app.models.domain import IndexStatus, RepositoryRecord


async def test_scanner_excludes_secrets_and_detects_structure(sample_git_repo: Path) -> None:
    files, structure = scan_repository(sample_git_repo)
    paths = {f.relative_path for f in files}
    assert ".env" not in paths
    assert "backend/services/auth_service.py" in paths
    assert "frontend/src/client.ts" in paths
    assert "python" in structure.languages
    assert "typescript" in structure.languages
    assert "FastAPI" in structure.frameworks


async def test_full_and_incremental_indexing_with_hybrid_search(
    sample_git_repo: Path,
    isolated_stores,
    test_settings,
) -> None:
    doc_store, vector_store, emb = isolated_stores
    indexer = RepositoryIndexer(doc_store, vector_store, emb, settings=test_settings)

    repo = RepositoryRecord(
        id="repo_test1",
        name="sample_app",
        source_type="local",
        local_path=str(sample_git_repo),
    )
    indexed = await indexer.index_repository(repo, incremental=False, sync_github=False)
    assert indexed.index_status == IndexStatus.READY
    assert indexed.chunk_count > 0
    assert indexed.commit_count == 2

    # Hybrid search locates exact identifier & semantic intent
    qvec = await emb.embed_query("get_user_profile missing null check user_id")
    hits = vector_store.hybrid_search(
        repository_id="repo_test1",
        query="get_user_profile user_id",
        query_vector=qvec,
        limit=5,
    )
    assert any(h["file_path"] == "backend/services/auth_service.py" for h in hits)

    # Modify a file and commit; incremental reindex should update chunks without duplicating
    new_file = sample_git_repo / "backend" / "services" / "health.py"
    new_file.write_text("def check_health() -> bool:\n    return True\n", encoding="utf-8")
    git_repo = Repo(sample_git_repo)
    git_repo.index.add(["backend/services/health.py"])
    git_repo.index.commit("Add health check")

    updated = await indexer.index_repository(indexed, incremental=True, sync_github=False)
    assert updated.index_status == IndexStatus.READY
    assert updated.commit_count == 3
    health_chunks = vector_store.scroll_chunks("repo_test1", file_path="backend/services/health.py")
    assert len(health_chunks) == 1
