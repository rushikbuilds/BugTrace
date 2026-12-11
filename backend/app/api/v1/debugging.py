"""Debugging session endpoints, SSE investigation streaming, and log uploads."""

from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from sse_starlette.sse import EventSourceResponse

from app.api.deps import get_debugging_service, get_report_service
from app.core.security import enforce_rate_limit, verify_api_auth
from app.models.domain import SessionStatus
from app.schemas.debugging import (
    CreateDebugSessionRequest,
    DebugSessionResponse,
    LogUploadResponse,
    StartDebugSessionResponse,
    UploadLogTextRequest,
)
from app.services.debugging_service import DebuggingService
from app.services.event_bus import get_event_bus
from app.services.report_service import ReportService

router = APIRouter(prefix="/debug", tags=["debugging"], dependencies=[Depends(verify_api_auth)])


@router.get("/sessions", response_model=list[DebugSessionResponse])
async def list_debug_sessions(
    repository_id: Optional[str] = None,
    limit: int = 30,
    debugging_service: DebuggingService = Depends(get_debugging_service),
) -> list[DebugSessionResponse]:
    sessions = await debugging_service.list_sessions(repository_id=repository_id, limit=limit)
    return [DebugSessionResponse.model_validate(s.model_dump()) for s in sessions]


@router.post(
    "/sessions",
    response_model=StartDebugSessionResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(enforce_rate_limit)],
)
async def create_debug_session(
    req: CreateDebugSessionRequest,
    debugging_service: DebuggingService = Depends(get_debugging_service),
) -> StartDebugSessionResponse:
    try:
        session = await debugging_service.create_session(req)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    debugging_service.start_investigation(session.id)
    return StartDebugSessionResponse(
        session_id=session.id,
        status="started",
        message="Repository investigation started",
    )


@router.get("/sessions/{session_id}", response_model=DebugSessionResponse)
async def get_debug_session(
    session_id: str,
    debugging_service: DebuggingService = Depends(get_debugging_service),
) -> DebugSessionResponse:
    session = await debugging_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Debug session not found")
    return DebugSessionResponse.model_validate(session.model_dump())


@router.get("/sessions/{session_id}/stream")
async def stream_debug_session(
    session_id: str,
    debugging_service: DebuggingService = Depends(get_debugging_service),
) -> EventSourceResponse:
    session = await debugging_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Debug session not found")

    event_bus = get_event_bus()

    async def event_generator():
        seen: set[tuple[str, str, str]] = set()
        for evt in session.events:
            key = (str(evt.get("event")), str(evt.get("timestamp")), str(evt.get("message")))
            seen.add(key)
            yield {"event": evt.get("event", "agent_progress"), "data": json.dumps(evt)}

        if session.status in {
            SessionStatus.COMPLETED,
            SessionStatus.INCONCLUSIVE,
            SessionStatus.FAILED,
        }:
            return

        async for evt in event_bus.subscribe(f"debug:{session_id}"):
            key = (str(evt.get("event")), str(evt.get("timestamp")), str(evt.get("message")))
            if key in seen:
                continue
            seen.add(key)
            yield {"event": evt.get("event", "agent_progress"), "data": json.dumps(evt)}

    return EventSourceResponse(event_generator())


@router.get("/sessions/{session_id}/report")
async def get_debug_report(
    session_id: str,
    debugging_service: DebuggingService = Depends(get_debugging_service),
    report_service: ReportService = Depends(get_report_service),
) -> dict[str, Any]:
    session = await debugging_service.get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Debug session not found")
    report = await report_service.get_report(session_id)
    if not report:
        return {
            "session_id": session_id,
            "status": session.status.value,
            "report": None,
            "message": "Report not yet available",
        }
    return {
        "session_id": session_id,
        "status": session.status.value,
        "report": report,
    }


@router.post("/sessions/{session_id}/logs", response_model=LogUploadResponse)
async def upload_session_log(
    session_id: str,
    request: Request,
    file: Optional[UploadFile] = File(default=None),
    debugging_service: DebuggingService = Depends(get_debugging_service),
) -> LogUploadResponse:
    filename = "diagnostic.log"
    content = ""

    if file is not None:
        filename = file.filename or filename
        raw_bytes = await file.read()
        content = raw_bytes.decode("utf-8", errors="replace")
    else:
        try:
            body = await request.json()
            parsed = UploadLogTextRequest.model_validate(body)
            filename = parsed.filename
            content = parsed.content
        except Exception as exc:
            raise HTTPException(
                status_code=400,
                detail="Provide either a multipart 'file' or JSON {filename, content}.",
            ) from exc

    if not content.strip():
        raise HTTPException(status_code=400, detail="Uploaded log content is empty.")

    try:
        entry = await debugging_service.attach_log(session_id, filename, content)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    return LogUploadResponse(
        log_id=entry.id,
        session_id=session_id,
        filename=entry.filename,
        parsed_summary=entry.parsed_summary,
    )
