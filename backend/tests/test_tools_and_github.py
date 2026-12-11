"""Tests for repository tools, Git tools, GitHub sync/tools, documentation tools, SSE, and fault tolerance."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.security import RateLimiter
from app.graph.workflow import build_debug_workflow
from app.ingestion.indexer import RepositoryIndexer
from app.integrations.github.client import GitHubClient
from app.integrations.grok.client import GrokLLMService
from app.main import create_app
from app.models.domain import IssueRecord, PullRequestRecord, RepositoryRecord
from app.tools.base import ToolContext
from app.tools.code_tools import get_code_tools
from app.tools.documentation_tools import get_documentation_tools
from app.tools.git_tools import get_git_tools
from app.tools.github_tools import get_github_tools


async def test_all_tool_categories_and_pydantic_validation(
    sample_git_repo: Path,
    isolated_stores,
    test_settings,
) -> None:
    doc_store, vector_store, emb = isolated_stores
    indexer = RepositoryIndexer(doc_store, vector_store, emb, settings=test_settings)
    repo = RepositoryRecord(
        id="repo_tools",
        name="sample_app",
        source_type="local",
        local_path=str(sample_git_repo),
    )
    repo = await indexer.index_repository(repo, incremental=False, sync_github=False)

    # Seed GitHub PR and Issue records
    pr = PullRequestRecord(
        id="repo_tools_pr_42",
        repository_id="repo_tools",
        number=42,
        title="Handle expired tokens safely",
        description="Adds token checks",
        author="octocat",
        state="merged",
        changed_files=["backend/services/auth_service.py"],
        patch_summary="--- backend/services/auth_service.py\n+ if user is None: raise ValueError()",
        comments=[{"author": "rev1", "body": "Make sure null check handles None"}],
        review_comments=[{"author": "rev2", "path": "auth_service.py", "body": "Check return value"}],
        merged_commit_sha=repo.indexed_commit,
    )
    issue = IssueRecord(
        id="repo_tools_issue_17",
        repository_id="repo_tools",
        number=17,
        title="Login returns 500 on expired token",
        description="TypeError in get_user_profile",
        labels=["bug"],
        state="open",
        author="reporter",
        comments=[{"author": "dev", "body": "Reproduced with expired token"}],
    )
    await doc_store.upsert_one("pull_requests", pr.id, pr.model_dump(mode="json"))
    await doc_store.upsert_one("issues", issue.id, issue.model_dump(mode="json"))

    ctx = ToolContext(
        repository=repo,
        doc_store=doc_store,
        vector_store=vector_store,
        embedding_service=emb,
    )

    code_tools = {t.name: t for t in get_code_tools()}
    git_tools = {t.name: t for t in get_git_tools()}
    gh_tools = {t.name: t for t in get_github_tools()}
    doc_tools = {t.name: t for t in get_documentation_tools()}

    # Code tools
    assert (await code_tools["get_symbol_definition"].invoke(ctx, {"symbol_name": "verify_token"}))["count"] >= 1
    assert (await code_tools["find_symbol_references"].invoke(ctx, {"symbol_name": "verify_token"}))["count"] >= 1
    assert (await code_tools["search_files"].invoke(ctx, {"query": "auth_service"}))["count"] == 1
    assert (await code_tools["get_file_metadata"].invoke(ctx, {"file_path": "backend/services/auth_service.py"}))["language"] == "python"
    assert "structure" in await code_tools["get_repository_structure"].invoke(ctx, {})
    assert "error" in await code_tools["get_file_content"].invoke(ctx, {"file_path": "../secret"})
    # Invalid Pydantic args return structured error
    assert "error" in await code_tools["get_file_content"].invoke(ctx, {"file_path": ""})

    # Git tools
    commits_res = await git_tools["list_recent_commits"].invoke(ctx, {"limit": 5})
    assert len(commits_res["commits"]) == 2
    sha = commits_res["commits"][0]["sha"]
    assert "diff" in await git_tools["get_commit_diff"].invoke(ctx, {"commit_sha": sha})
    assert (await git_tools["get_file_history"].invoke(ctx, {"file_path": "backend/services/auth_service.py"}))["count"] == 1
    assert (await git_tools["find_commits_affecting_symbol"].invoke(ctx, {"symbol_name": "verify_token"}))["count"] >= 1

    # GitHub tools
    assert (await gh_tools["search_issues"].invoke(ctx, {"query": "expired token"}))["count"] == 1
    assert (await gh_tools["get_issue_details"].invoke(ctx, {"number": 17}))["number"] == 17
    assert (await gh_tools["search_pull_requests"].invoke(ctx, {"query": "expired"}))["count"] == 1
    assert (await gh_tools["get_pr_details"].invoke(ctx, {"number": 42}))["number"] == 42
    assert "auth_service" in (await gh_tools["get_pr_diff"].invoke(ctx, {"number": 42}))["patch_summary"]
    assert len((await gh_tools["get_pr_comments"].invoke(ctx, {"number": 42}))["review_comments"]) == 1

    # Documentation tools
    assert (await doc_tools["search_repository_docs"].invoke(ctx, {"query": "JWT"}))["count"] >= 1
    assert "Sample Auth App" in (await doc_tools["get_documentation_file"].invoke(ctx, {"file_path": "README.md"}))["content"]


async def test_github_client_pagination_and_sync(monkeypatch, test_settings) -> None:
    class FakeResponse:
        def __init__(self, status_code: int, payload, headers: dict[str, str] | None = None):
            self.status_code = status_code
            self._payload = payload
            self.headers = headers or {}

        def json(self):
            return self._payload

        def raise_for_status(self):
            return None

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url: str, headers=None, params=None):
            if url.endswith("/pulls"):
                return FakeResponse(
                    200,
                    [
                        {
                            "number": 5,
                            "title": "Fix bug",
                            "body": "Details",
                            "user": {"login": "dev"},
                            "state": "closed",
                            "merged_at": "2026-01-01T00:00:00Z",
                            "merge_commit_sha": "deadbeef",
                            "base": {"ref": "main"},
                            "head": {"ref": "fix"},
                        }
                    ],
                )
            if "/pulls/5/files" in url:
                return FakeResponse(200, [{"filename": "app.py", "patch": "+fix"}])
            if "/issues" in url and "/comments" not in url:
                return FakeResponse(
                    200,
                    [
                        {"number": 5, "pull_request": {}},  # PR should be filtered out
                        {
                            "number": 9,
                            "title": "Crash report",
                            "body": "500 error",
                            "labels": [{"name": "bug"}],
                            "state": "open",
                            "user": {"login": "user1"},
                            "assignees": [],
                            "comments": 0,
                        },
                    ],
                )
            return FakeResponse(200, [])

    monkeypatch.setattr("app.integrations.github.client.httpx.AsyncClient", FakeAsyncClient)
    gh = GitHubClient(test_settings)
    prs = await gh.sync_pull_requests("repo_1", "owner", "repo", max_items=10)
    issues = await gh.sync_issues("repo_1", "owner", "repo", max_items=10)
    assert len(prs) == 1 and prs[0].state == "merged"
    assert len(issues) == 1 and issues[0].number == 9


async def test_agent_failure_resilience_in_workflow(
    sample_git_repo: Path,
    isolated_stores,
    test_settings,
    monkeypatch,
) -> None:
    doc_store, vector_store, emb = isolated_stores
    indexer = RepositoryIndexer(doc_store, vector_store, emb, settings=test_settings)
    repo = RepositoryRecord(
        id="repo_res",
        name="sample_app",
        source_type="local",
        local_path=str(sample_git_repo),
    )
    repo = await indexer.index_repository(repo, incremental=False, sync_github=False)

    async def broken_commit_fallback(*args, **kwargs):
        raise RuntimeError("Simulated commit agent crash")

    monkeypatch.setattr(
        "app.agents.commit_analyzer.CommitHistoryAgent.deterministic_fallback",
        broken_commit_fallback,
    )

    llm = GrokLLMService(test_settings)
    ctx = ToolContext(
        repository=repo,
        doc_store=doc_store,
        vector_store=vector_store,
        embedding_service=emb,
        session_id="sess_res",
    )
    workflow = build_debug_workflow(ctx, llm)
    result = await workflow.ainvoke(
        {
            "session_id": "sess_res",
            "repository_id": repo.id,
            "user_query": "Why does get_user_profile crash?",
            "log_inputs": [],
            "investigation_options": {"include_git_history": True, "include_github_data": False},
            "agent_findings": {},
            "iteration_count": 0,
            "max_iterations": 1,
            "token_usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            "errors": [],
        }
    )
    assert len(result["errors"]) >= 1
    assert result["final_report"]["status"] == "conclusive"


def test_rate_limiter_enforces_429() -> None:
    limiter = RateLimiter(max_requests_per_minute=2)
    limiter.check("127.0.0.1")
    limiter.check("127.0.0.1")
    with pytest.raises(HTTPException) as exc:
        limiter.check("127.0.0.1")
    assert exc.value.status_code == 429


def test_multipart_log_upload_and_sse_stream_endpoint(
    sample_git_repo: Path,
    isolated_stores,
) -> None:
    app = create_app()
    with TestClient(app) as client:
        reg = client.post(
            "/api/v1/repositories",
            json={"name": "sse-repo", "source_type": "local", "local_path": str(sample_git_repo)},
        )
        repo_id = reg.json()["id"]
        client.post(f"/api/v1/repositories/{repo_id}/sync")

        dbg = client.post(
            "/api/v1/debug/sessions",
            json={"repository_id": repo_id, "query": "Why does verify_token return None?"},
        )
        session_id = dbg.json()["session_id"]

        # Multipart file upload
        upload = client.post(
            f"/api/v1/debug/sessions/{session_id}/logs",
            files={"file": ("app.log", b"TypeError: NoneType object is not subscriptable", "text/plain")},
        )
        assert upload.status_code == 200
        assert upload.json()["filename"] == "app.log"

        # Wait for completion then verify SSE replay stream
        for _ in range(30):
            s = client.get(f"/api/v1/debug/sessions/{session_id}").json()
            if s["status"] in {"completed", "inconclusive", "failed"}:
                break
            time.sleep(0.1)

        with client.stream("GET", f"/api/v1/debug/sessions/{session_id}/stream") as resp:
            assert resp.status_code == 200
            body = "".join(resp.iter_text())
            assert "session_started" in body
            assert "report_completed" in body
