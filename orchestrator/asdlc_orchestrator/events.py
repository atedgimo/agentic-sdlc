"""In-process event hub feeding the SSE stream.

Every persisted task change and every status line is published here; each SSE client
holds a queue. A ring buffer keeps the last events so a reconnecting client can resume
from its `Last-Event-ID` without missing anything.
"""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from datetime import datetime, timezone
from typing import Any

log = logging.getLogger(__name__)


class EventHub:
    def __init__(self, buffer: int = 500, queue_size: int = 1000) -> None:
        self._buffer: deque[dict[str, Any]] = deque(maxlen=buffer)
        self._subs: set[asyncio.Queue[dict[str, Any]]] = set()
        self._next_id = 1
        self._queue_size = queue_size

    @property
    def latest_id(self) -> int:
        return self._next_id - 1

    def publish(self, event: dict[str, Any]) -> dict[str, Any]:
        ev = {"id": self._next_id, "at": datetime.now(timezone.utc).isoformat(), **event}
        self._next_id += 1
        self._buffer.append(ev)
        for q in list(self._subs):
            try:
                q.put_nowait(ev)
            except asyncio.QueueFull:  # a stalled client: drop it rather than block the engine
                log.warning("dropping a slow SSE subscriber")
                self._subs.discard(q)
        return ev

    def subscribe(self) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=self._queue_size)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self._subs.discard(q)

    def replay(self, since_id: int) -> list[dict[str, Any]]:
        """Events with id > since_id still in the buffer (oldest first)."""
        return [e for e in self._buffer if e["id"] > since_id]

    @property
    def subscribers(self) -> int:
        return len(self._subs)


def sse(event: str, data: str, event_id: int | None = None) -> str:
    """One Server-Sent Events frame."""
    head = f"id: {event_id}\n" if event_id is not None else ""
    body = "\n".join(f"data: {line}" for line in data.splitlines() or [""])
    return f"{head}event: {event}\n{body}\n\n"
