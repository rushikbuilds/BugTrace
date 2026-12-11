"""Tests for log parsing, LangGraph multi-agent workflow, mocked Grok tool calling, and inconclusive handling."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from app.graph.workflow import build_debug_workflow
from app.ingestion.indexer import RepositoryIndexer
from app.integrations.grok.client import GrokLLMService
from app.models.domain import LogEntry, RepositoryRecord
from app.tools.base import ToolContext
from app.tools.log_tools import parse_log_content_deterministic


def test_deterministic_log_parser_extracts_python_and_js_traces() -> None:
    log_text = """2026-12-10T10:00:01Z ERROR Auth failed
Traceback (most recent call last):
  File "backend/services/auth_service.py", line 12, in get_user_profile
    return user["user_id"]
TypeError: 'NoneType' object is not subscriptable
TypeError: Cannot read properties of undefined
    at AuthService.validateToken (frontend/src/client.ts:10:5)
"""
    parsed = parse_log_content_deterministic(log_text)
    assert parsed["timestamps_found"] == 1
    assert len(parsed["exceptions"]) >= 1
    assert parsed["exceptions"][0]["error_type"] == "TypeError"
    assert any(f["file"] == "backend/services/auth_service.py" and f["line"] == 12 for f in parsed["stack_frames"])


async def test_langgraph_workflow_deterministic_fallback_conclusive(
    sample_git_repo: Path,
    isolated_stores,
    test_settings,
) -> None:
    doc_store, vector_store, emb = isolated_stores
    indexer = RepositoryIndexer(doc_store, vector_store, emb, settings=test_settings)
    repo = RepositoryRecord(
        id="repo_wf",
        name="sample_app",
        source_type="local",
        local_path=str(sample_git_repo),
    )
    repo = await indexer.index_repository(repo, incremental=False, sync_github=False)

    log_entry = LogEntry(
        id="log_1",
        session_id="sess_1",
        filename="error.log",
        content='Traceback (most recent call last):\n  File "backend/services/auth_service.py", line 12, in get_user_profile\nTypeError: NoneType is not subscriptable',
    )
    await doc_store.upsert_one("logs", log_entry.id, log_entry.model_dump(mode="json"))

    llm = GrokLLMService(test_settings)
    ctx = ToolContext(
        repository=repo,
        doc_store=doc_store,
        vector_store=vector_store,
        embedding_service=emb,
        session_id="sess_1",
    )
    workflow = build_debug_workflow(ctx, llm)
    result = await workflow.ainvoke(
        {
            "session_id": "sess_1",
            "repository_id": repo.id,
            "user_query": "Why does get_user_profile crash with TypeError?",
            "log_inputs": [log_entry.model_dump(mode="json")],
            "investigation_options": {"include_git_history": True, "include_github_data": False},
            "agent_findings": {},
            "iteration_count": 0,
            "max_iterations": 2,
            "token_usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            "errors": [],
        }
    )

    report = result["final_report"]
    assert report["status"] == "conclusive"
    assert any(
        ev.get("file") == "backend/services/auth_service.py" for ev in report["evidence"]
    )
    assert report["confidence_assessment"]["score"] > 0.5


async def test_langgraph_workflow_with_mocked_grok_tool_calls(
    sample_git_repo: Path,
    isolated_stores,
    test_settings,
) -> None:
    doc_store, vector_store, emb = isolated_stores
    indexer = RepositoryIndexer(doc_store, vector_store, emb, settings=test_settings)
    repo = RepositoryRecord(
        id="repo_grok",
        name="sample_app",
        source_type="local",
        local_path=str(sample_git_repo),
    )
    repo = await indexer.index_repository(repo, incremental=False, sync_github=False)

    class MockCompletions:
        async def create(self, **kwargs):
            msgs = kwargs["messages"]
            sys_msg = msgs[0]["content"]
            tools = kwargs.get("tools")

            # Orchestrator JSON endpoints
            if not tools:
                if "Classify the debugging query" in sys_msg:
                    content = json.dumps(
                        {
                            "problem_summary": "get_user_profile throws TypeError on None user",
                            "has_stack_trace_or_logs": False,
                            "suspected_regression": True,
                            "needs_historical_issues": False,
                        }
                    )
                elif "Investigation Orchestrator" in sys_msg:
                    content = json.dumps(
                        {
                            "investigation_tasks": [
                                {"agent": "code_search", "task": "Inspect get_user_profile"}
                            ]
                        }
                    )
                elif "Evaluate whether collected findings" in sys_msg:
                    content = json.dumps({"sufficient": True, "evidence_gaps": []})
                elif "Synthesize an evidence-backed Root Cause Report" in sys_msg:
                    content = json.dumps(
                        {
                            "status": "conclusive",
                            "problem_summary": "get_user_profile crashes when verify_token returns None",
                            "root_cause": {
                                "title": "Missing null check on verify_token result",
                                "description": "get_user_profile subscripts user['user_id'] without checking if user is None.",
                            },
                            "failure_mechanism": [
                                "verify_token returns None for empty/expired token",
                                "get_user_profile indexes None['user_id']",
                            ],
                            "contributing_factors": ["No defensive guard before dictionary access"],
                            "suggested_fix": {
                                "description": "Check `if user is None` before accessing user['user_id'].",
                                "relevant_files": ["backend/services/auth_service.py"],
                                "implementation": "Raise HTTP 401 when verify_token returns None.",
                            },
                            "verification": ["Call get_user_profile('expired') and assert 401/ValueError."],
                            "unverified_assumptions": [],
                            "alternative_explanations": [],
                            "limitations": [],
                        }
                    )
                else:
                    content = json.dumps(
                        {
                            "finding": "Missing null check in get_user_profile",
                            "evidence": [
                                {
                                    "type": "source_code",
                                    "file": "backend/services/auth_service.py",
                                    "start_line": 9,
                                    "end_line": 12,
                                    "description": "user['user_id'] called without checking None",
                                    "is_direct": True,
                                }
                            ],
                            "observations": ["verify_token returns None when token == 'expired'"],
                            "hypotheses": [],
                            "reasoning": "Null dereference on None dict",
                            "confidence": 0.92,
                        }
                    )
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=None))],
                    usage=SimpleNamespace(prompt_tokens=20, completion_tokens=15, total_tokens=35),
                )

            # First turn of tool loop -> invoke hybrid_code_search
            if len(msgs) == 2:
                tc = SimpleNamespace(
                    id="call_1",
                    function=SimpleNamespace(
                        name="hybrid_code_search",
                        arguments=json.dumps({"query": "get_user_profile"}),
                    ),
                )
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[tc]))],
                    usage=SimpleNamespace(prompt_tokens=30, completion_tokens=10, total_tokens=40),
                )

            # Second turn -> return structured finding JSON
            finding_json = json.dumps(
                {
                    "finding": "Missing null check in get_user_profile",
                    "evidence": [
                        {
                            "type": "source_code",
                            "file": "backend/services/auth_service.py",
                            "start_line": 9,
                            "end_line": 12,
                            "description": "user['user_id'] accessed without None check",
                            "is_direct": True,
                        }
                    ],
                    "observations": ["verify_token returns None on expired token"],
                    "hypotheses": [],
                    "reasoning": "Missing validation causes TypeError",
                    "confidence": 0.9,
                }
            )
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=finding_json, tool_calls=None))],
                usage=SimpleNamespace(prompt_tokens=40, completion_tokens=20, total_tokens=60),
            )

    mock_client = SimpleNamespace(chat=SimpleNamespace(completions=MockCompletions()))
    llm = GrokLLMService(test_settings, openai_client=mock_client)
    ctx = ToolContext(
        repository=repo,
        doc_store=doc_store,
        vector_store=vector_store,
        embedding_service=emb,
        session_id="sess_grok",
    )
    workflow = build_debug_workflow(ctx, llm)
    result = await workflow.ainvoke(
        {
            "session_id": "sess_grok",
            "repository_id": repo.id,
            "user_query": "Why does get_user_profile fail on expired tokens?",
            "log_inputs": [],
            "investigation_options": {"include_git_history": False, "include_github_data": False},
            "agent_findings": {},
            "iteration_count": 0,
            "max_iterations": 2,
            "token_usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            "errors": [],
        }
    )

    assert result["final_report"]["status"] == "conclusive"
    assert result["token_usage"]["total_tokens"] > 0
    assert result["agent_findings"]["code_search"]["tool_calls_used"] == 1


async def test_inconclusive_when_no_evidence_found(
    isolated_stores,
    test_settings,
    tmp_path: Path,
) -> None:
    doc_store, vector_store, emb = isolated_stores
    empty_dir = tmp_path / "empty_repo"
    empty_dir.mkdir()
    repo = RepositoryRecord(
        id="repo_empty",
        name="empty_repo",
        source_type="local",
        local_path=str(empty_dir),
    )
    llm = GrokLLMService(test_settings)
    ctx = ToolContext(
        repository=repo,
        doc_store=doc_store,
        vector_store=vector_store,
        embedding_service=emb,
        session_id="sess_empty",
    )
    workflow = build_debug_workflow(ctx, llm)
    result = await workflow.ainvoke(
        {
            "session_id": "sess_empty",
            "repository_id": repo.id,
            "user_query": "Why did quantum flux capacitor fail?",
            "log_inputs": [],
            "investigation_options": {"include_git_history": False, "include_github_data": False},
            "agent_findings": {},
            "iteration_count": 0,
            "max_iterations": 1,
            "token_usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
            "errors": [],
        }
    )
    assert result["final_report"]["status"] == "inconclusive"
