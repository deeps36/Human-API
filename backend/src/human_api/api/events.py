"""WebSocket fan-out. Services run in worker threads; sockets live on the event loop."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from fastapi import WebSocket


class Broadcaster:
    def __init__(self) -> None:
        self._sockets: set[WebSocket] = set()
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def add(self, ws: WebSocket) -> None:
        with self._lock:
            self._sockets.add(ws)

    def remove(self, ws: WebSocket) -> None:
        with self._lock:
            self._sockets.discard(ws)

    def publish(self, event: dict[str, Any]) -> None:
        if self._loop is None:
            return
        with self._lock:
            sockets = list(self._sockets)
        for ws in sockets:
            asyncio.run_coroutine_threadsafe(self._send(ws, event), self._loop)

    async def _send(self, ws: WebSocket, event: dict[str, Any]) -> None:
        try:
            await ws.send_json(event)
        except Exception:
            self.remove(ws)
