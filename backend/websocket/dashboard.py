import json
from typing import Dict, List
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

router = APIRouter()


class DashboardWSManager:
    """Manages business-scoped WebSocket connections for the live SaaS dashboard."""

    def __init__(self) -> None:
        self.connections: Dict[int, List[WebSocket]] = {}

    async def connect(self, websocket: WebSocket, business_id: int = 1) -> None:
        await websocket.accept()
        self.connections.setdefault(business_id, []).append(websocket)

    def disconnect(self, websocket: WebSocket, business_id: int = 1) -> None:
        conns = self.connections.get(business_id, [])
        if websocket in conns:
            conns.remove(websocket)

    async def broadcast(self, event: str, data: dict, business_id: int = 1) -> None:
        payload = json.dumps({"event": event, "data": data}, default=str)
        dead: List[WebSocket] = []
        for ws in self.connections.get(business_id, []):
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws, business_id)


dashboard_ws_manager = DashboardWSManager()


@router.websocket("/ws/dashboard")
async def dashboard_websocket(websocket: WebSocket, business_id: int = 1):
    await dashboard_ws_manager.connect(websocket, business_id)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        dashboard_ws_manager.disconnect(websocket, business_id)
