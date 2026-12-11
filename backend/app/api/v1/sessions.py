"""Convenience router for session listing/inspection."""

from fastapi import APIRouter

from app.api.v1.debugging import list_debug_sessions

router = APIRouter(prefix="/sessions", tags=["sessions"])
router.add_api_route("", list_debug_sessions, methods=["GET"])
