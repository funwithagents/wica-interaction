"""The link to a realtime server: JSON events both ways (specs/realtime-agent.md, "Servers").

``Connection`` is the seam the agent talks through: the fake server stands in its place in the
fast tests. ``WebsocketConnection`` is the real one.
"""

from __future__ import annotations

import json
from typing import Any, Protocol

import websockets


class Connection(Protocol):
    async def send(self, event: dict[str, Any]) -> None:
        """Send one client event."""
        ...

    async def receive(self) -> dict[str, Any] | None:
        """The next server event, or ``None`` once the connection is closed."""
        ...

    async def close(self) -> None: ...


class WebsocketConnection:
    """A websocket session on a server speaking the OpenAI Realtime protocol."""

    def __init__(self, ws: websockets.ClientConnection) -> None:
        self._ws = ws

    @classmethod
    async def open(
        cls,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        open_timeout: float = 60.0,
    ) -> WebsocketConnection:
        ws = await websockets.connect(
            url,
            additional_headers=headers or {},
            open_timeout=open_timeout,
            max_size=None,
        )
        return cls(ws)

    async def send(self, event: dict[str, Any]) -> None:
        await self._ws.send(json.dumps(event))

    async def receive(self) -> dict[str, Any] | None:
        try:
            raw = await self._ws.recv()
        except websockets.ConnectionClosed:
            return None
        return json.loads(raw)

    async def close(self) -> None:
        await self._ws.close()
