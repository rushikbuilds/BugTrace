"""Debugging session orchestration, log upload, and SSE event streaming service."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from app.core.config import Settings, get_settings
from app.core.logging import redact_secrets
from app.graph.workflow import build_debug_workflow
from app.ingestion.embedding_service import EmbeddingService
from app.integrations.grok.client import GrokLLMService
from app.integrations.mongodb.store import DocumentStore
from app.integrations.qdrant.vector_store import QdrantVectorStore
from app.models.domain import DebugSessionRecord, LogEntry, RepositoryRecord, SessionStatus
from app.schemas.debugging import CreateDebugSessionRequest
from app.services.event_bus import EventBus
from app.tools.base import ToolContext
from app.tools.log_tools import parse_log_content_deterministic

logger = logging.getLogger(__name__)


class DebuggingService:
    def __init__(
        self,
        doc_store: DocumentStore,
        vector_store: QdrantVectorStore,
        embedding_service: EmbeddingService,
        llm_service: GrokLLMService,
        event_bus: EventBus,
        settings: Optional[Settings] = None,
    ) -> None:
        self.doc_store = doc_store
        self.vector_store = vector_store
        self.embedding_service = embedding_service
        self.llm_service = llm_service
        self.event_bus = event_bus
        self.settings = settings or get_settings()
        self._tasks: dict[str, asyncio.Task[None]] = {}

    async def create_session(self, req: CreateDebugSessionRequest) -> DebugSessionRecord:
        repo_doc = await self.doc_store.get_one("repositories", req.repository_id)
        if not repo_doc:
            raise ValueError(f"Repository '{req.repository_id}' not found.")

        session_id = f"session_{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        log_ids = list(req.log_ids)

        if req.inline_log_text and req.inline_log_text.strip():
            log_entry = await self._store_log(
                session_id=session_id,
                filename="inline.log",
                content=req.inline_log_text,
            )
            log_ids.append(log_entry.id)

        session = DebugSessionRecord(
            id=session_id,
            repository_id=req.repository_id,
            query=req.query,
            status=SessionStatus.CREATED,
            log_ids=log_ids,
            investigation_options=req.investigation_options.model_dump(),
            created_at=now,
            updated_at=now,
        )
        await self.doc_store.upsert_one("debug_sessions", session_id, session.model_dump(mode="json"))
        return session

    async def _store_log(self, session_id: str, filename: str, content: str) -> LogEntry:
        redacted = redact_secrets(
            content[: self.settings.max_log_size_bytes],
            extra_secrets=[self.settings.xai_api_key, self.settings.github_token],
        )
        parsed = parse_log_content_deterministic(redacted)
        entry = LogEntry(
            id=f"log_{uuid.uuid4().hex[:10]}",
            session_id=session_id,
            filename=filename[:120],
            content=redacted,
            parsed_summary=parsed,
        )
        await self.doc_store.upsert_one("logs", entry.id, entry.model_dump(mode="json"))
        return entry

    async def attach_log(self, session_id: str, filename: str, content: str) -> LogEntry:
        doc = await self.doc_store.get_one("debug_sessions", session_id)
        if not doc:
            raise ValueError(f"Debug session '{session_id}' not found.")
        session = DebugSessionRecord.model_validate(doc)
        entry = await self._store_log(session_id, filename, content)
        if entry.id not in session.log_ids:
            session.log_ids.append(entry.id)
        session.updated_at = datetime.now(timezone.utc)
        await self.doc_store.upsert_one("debug_sessions", session_id, session.model_dump(mode="json"))
        return entry

    async def get_session(self, session_id: str) -> Optional[DebugSessionRecord]:
        doc = await self.doc_store.get_one("debug_sessions", session_id)
        return DebugSessionRecord.model_validate(doc) if doc else None

    async def list_sessions(
        self, repository_id: Optional[str] = None, limit: int = 50
    ) -> list[DebugSessionRecord]:
        filters = {"repository_id": repository_id} if repository_id else None
        docs = await self.doc_store.find(
            "debug_sessions",
            filters=filters,
            sort_by="created_at",
            descending=True,
            limit=limit,
        )
        return [DebugSessionRecord.model_validate(d) for d in docs]

    def start_investigation(self, session_id: str) -> None:
        task = asyncio.create_task(self.run_investigation(session_id))
        self._tasks[session_id] = task

    async def run_investigation(self, session_id: str) -> DebugSessionRecord:
        doc = await self.doc_store.get_one("debug_sessions", session_id)
        if not doc:
            raise ValueError(f"Session '{session_id}' not found.")
        session = DebugSessionRecord.model_validate(doc)
        repo_doc = await self.doc_store.get_one("repositories", session.repository_id)
        if not repo_doc:
            raise ValueError(f"Repository '{session.repository_id}' not found.")
        repo = RepositoryRecord.model_validate(repo_doc)

        session.status = SessionStatus.RUNNING
        session.updated_at = datetime.now(timezone.utc)
        await self.doc_store.upsert_one("debug_sessions", session_id, session.model_dump(mode="json"))

        async def _emit(event_type: str, message: str, payload: dict[str, Any]) -> None:
            evt = {
                "event": event_type,
                "session_id": session_id,
                "message": message,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                **payload,
            }
            session.events.append(evt)
            session.updated_at = datetime.now(timezone.utc)
            await self.doc_store.upsert_one(
                "debug_sessions", session_id, session.model_dump(mode="json")
            )
            await self.event_bus.publish(f"debug:{session_id}", evt)

        await _emit(
            "session_started",
            f"Started root cause investigation for {repo.name}",
            {"repository_id": repo.id},
        )

        try:
            logs = await self.doc_store.find("logs", filters={"session_id": session_id}, limit=20)
            tool_ctx = ToolContext(
                repository=repo,
                doc_store=self.doc_store,
                vector_store=self.vector_store,
                embedding_service=self.embedding_service,
                session_id=session_id,
            )
            workflow = build_debug_workflow(
                tool_ctx=tool_ctx,
                llm_service=self.llm_service,
                emit=_emit,
            )
            max_iter = (
                session.investigation_options.get("max_iterations")
                or self.settings.max_investigation_iterations
            )
            initial_state = {
                "session_id": session_id,
                "repository_id": repo.id,
                "user_query": session.query,
                "log_inputs": logs,
                "investigation_options": session.investigation_options,
                "agent_findings": {},
                "iteration_count": 0,
                "max_iterations": max_iter,
                "token_usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                "errors": [],
            }
            final_state = await asyncio.wait_for(
                workflow.ainvoke(initial_state),
                timeout=float(self.settings.investigation_timeout_seconds),
            )
            report = final_state.get("final_report") or {}
            session.agent_findings = final_state.get("agent_findings") or {}
            session.final_report = report
            session.token_usage = final_state.get("token_usage") or {}
            session.status = (
                SessionStatus.INCONCLUSIVE
                if report.get("status") == "inconclusive"
                else SessionStatus.COMPLETED
            )
            session.updated_at = datetime.now(timezone.utc)
            await self.doc_store.upsert_one(
                "debug_sessions", session_id, session.model_dump(mode="json")
            )
            return session
        except Exception as exc:
            logger.exception("Debugging session %s failed", session_id)
            session.status = SessionStatus.FAILED
            session.error_message = str(exc)
            session.updated_at = datetime.now(timezone.utc)
            await self.doc_store.upsert_one(
                "debug_sessions", session_id, session.model_dump(mode="json")
            )
            await _emit("session_failed", f"Investigation failed: {exc}", {"error": str(exc)})
            return session
