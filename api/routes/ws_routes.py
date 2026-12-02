"""
ws_routes.py — WebSocket endpoint for real-time cluster/task updates.

Clients connect at:  ws://localhost:8000/api/ws/{tenant_id}?token=<jwt>

The server sends JSON events whenever the sync engine writes new clusters:
  { "type": "clusters_updated", "tenant_id": "asaar-medical" }
  { "type": "ping" }

Clients should reconnect with exponential back-off on disconnect.
"""

import asyncio
import json
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from auth import decode_token        # lightweight JWT decode (no DB call)

router = APIRouter()

# ── Connection registry ────────────────────────────────────────────────────────
# Maps tenant_id → set of WebSocket connections

class _ConnectionManager:
    def __init__(self):
        self._connections: dict[str, set[WebSocket]] = {}

    async def connect(self, ws: WebSocket, tenant_id: str):
        await ws.accept()
        self._connections.setdefault(tenant_id, set()).add(ws)

    def disconnect(self, ws: WebSocket, tenant_id: str):
        conns = self._connections.get(tenant_id, set())
        conns.discard(ws)

    async def broadcast(self, tenant_id: str, payload: dict):
        """Send payload to all connections for a tenant. Dead sockets are removed."""
        dead = set()
        for ws in list(self._connections.get(tenant_id, set())):
            try:
                await ws.send_text(json.dumps(payload))
            except Exception:
                dead.add(ws)
        for ws in dead:
            self.disconnect(ws, tenant_id)

    async def broadcast_all(self, payload: dict):
        """Broadcast to every connected tenant (used by sync engine)."""
        for tenant_id in list(self._connections.keys()):
            await self.broadcast(tenant_id, payload)


manager = _ConnectionManager()


@router.websocket("/{tenant_id}")
async def ws_endpoint(
    ws: WebSocket,
    tenant_id: str,
    token: str = Query(...),
):
    """
    Authenticate via JWT query param, then keep the connection alive.
    Sends a 'ping' every 30 s to prevent proxy timeouts.
    """
    # Validate token
    try:
        payload = decode_token(token)
        # Verify this user has access to the requested tenant
        user_tenants = payload.get("tenant_ids", []) or []
        role = payload.get("role", "")
        if role != "cbs_admin" and tenant_id not in user_tenants:
            await ws.close(code=4003, reason="Forbidden")
            return
    except Exception:
        await ws.close(code=4001, reason="Unauthorized")
        return

    await manager.connect(ws, tenant_id)
    try:
        while True:
            # Keep-alive ping every 30 s; client may also send pings
            await asyncio.sleep(30)
            await ws.send_text(json.dumps({"type": "ping"}))
    except WebSocketDisconnect:
        pass
    finally:
        manager.disconnect(ws, tenant_id)
