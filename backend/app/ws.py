from collections import defaultdict
from typing import Any

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self._connections: dict[int, list[WebSocket]] = defaultdict(list)

    async def connect(self, task_id: int, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections[task_id].append(websocket)

    def disconnect(self, task_id: int, websocket: WebSocket) -> None:
        connections = self._connections.get(task_id, [])
        if websocket in connections:
            connections.remove(websocket)

    async def broadcast(self, task_id: int, payload: dict[str, Any]) -> None:
        stale = []
        for websocket in self._connections.get(task_id, []):
            try:
                await websocket.send_json(payload)
            except RuntimeError:
                stale.append(websocket)
        for websocket in stale:
            self.disconnect(task_id, websocket)


manager = ConnectionManager()
