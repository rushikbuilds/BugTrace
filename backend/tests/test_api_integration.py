"""FastAPI end-to-end integration tests for repository and debugging endpoints."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import create_app


def test_api_repository_and_debugging_lifecycle(
    sample_git_repo: Path,
    isolated_stores,
) -> None:
    app = create_app()
    with TestClient(app) as client:
        # Health check
        health = client.get("/health")
        assert health.status_code == 200

        # Reject invalid remote URL
        bad_reg = client.post(
            "/api/v1/repositories",
            json={"source_type": "remote", "url": "http://localhost/internal/repo"},
        )
        assert bad_reg.status_code == 400

        # Register local repository
        reg = client.post(
            "/api/v1/repositories",
            json={"name": "sample-auth", "source_type": "local", "local_path": str(sample_git_repo)},
        )
        assert reg.status_code == 201
        repo_id = reg.json()["id"]

        # Trigger indexing via /sync (synchronous wait)
        sync_resp = client.post(f"/api/v1/repositories/{repo_id}/sync")
        assert sync_resp.status_code == 200
        assert sync_resp.json()["index_status"] == "READY"
        assert sync_resp.json()["chunk_count"] > 0

        # Hybrid search endpoint
        search_resp = client.post(
            f"/api/v1/repositories/{repo_id}/search",
            json={"query": "verify_token", "mode": "hybrid"},
        )
        assert search_resp.status_code == 200
        assert len(search_resp.json()["results"]) >= 1

        # Read file endpoint + path traversal rejection
        file_resp = client.get(
            f"/api/v1/repositories/{repo_id}/files",
            params={"path": "backend/services/auth_service.py"},
        )
        assert file_resp.status_code == 200
        assert "verify_token" in file_resp.json()["content"]

        trav_resp = client.get(
            f"/api/v1/repositories/{repo_id}/files",
            params={"path": "../../etc/passwd"},
        )
        assert trav_resp.status_code == 403

        # Start debugging session with inline log
        dbg_resp = client.post(
            "/api/v1/debug/sessions",
            json={
                "repository_id": repo_id,
                "query": "Why does get_user_profile crash with TypeError?",
                "inline_log_text": 'Traceback:\n  File "backend/services/auth_service.py", line 12, in get_user_profile\nTypeError: NoneType',
            },
        )
        assert dbg_resp.status_code == 202
        session_id = dbg_resp.json()["session_id"]

        # Poll until session completes
        final_session = None
        for _ in range(30):
            s_resp = client.get(f"/api/v1/debug/sessions/{session_id}")
            assert s_resp.status_code == 200
            data = s_resp.json()
            if data["status"] in {"completed", "inconclusive", "failed"}:
                final_session = data
                break
            time.sleep(0.1)

        assert final_session is not None
        assert final_session["status"] == "completed"

        report_resp = client.get(f"/api/v1/debug/sessions/{session_id}/report")
        assert report_resp.status_code == 200
        assert report_resp.json()["report"]["status"] == "conclusive"

        # Upload extra log via JSON
        log_resp = client.post(
            f"/api/v1/debug/sessions/{session_id}/logs",
            json={"filename": "extra.log", "content": "ERROR: token expired"},
        )
        assert log_resp.status_code == 200

        # Delete repository cleans up everything
        del_resp = client.delete(f"/api/v1/repositories/{repo_id}")
        assert del_resp.status_code == 200
        assert client.get(f"/api/v1/repositories/{repo_id}").status_code == 404
