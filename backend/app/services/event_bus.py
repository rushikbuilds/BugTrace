"""In-process pub/sub event bus for SSE streaming of indexing and debugging sessions."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any, AsyncIterator


class EventBus:
    """Broadcasts structured SSE events to active subscribers by channel ID."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)

    async def publish(self, channel_id: str, event: dict[str, Any]) -> None:
        queues = list(self._subscribers.get(channel_id, []))
        for q in queues:
            await q.put(event)

    async def subscribe(self, channel_id: str) -> AsyncIterator[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers[channel_id].append(q)
        try:
            while True:
                item = await q.get()
                yield item
                if item.get("event") in {"report_completed", "session_failed", "index_completed", "index_failed"}:
                    break
        finally:
            if q in self._subscribers.get(channel_id, []):
                self._subscribers[channel_id].remove(q)


_event_bus = EventBus()


def get_event_bus() -> EventBus:
    return _event_bus
