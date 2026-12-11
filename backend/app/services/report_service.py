"""Root cause report service helpers."""

from __future__ import annotations

from typing import Any, Optional

from app.integrations.mongodb.store import DocumentStore


class ReportService:
    def __init__(self, doc_store: DocumentStore) -> None:
        self.doc_store = doc_store

    async def get_report(self, session_id: str) -> Optional[dict[str, Any]]:
        session = await self.doc_store.get_one("debug_sessions", session_id)
        if not session:
            return None
        return session.get("final_report")
