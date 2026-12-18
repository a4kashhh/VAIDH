import json
from collections import defaultdict
from typing import Any

from fastapi import WebSocket


class ConnectionManager:
    """
    Manages WebSocket connections per (document_id, branch_id) for live presence
    and real-time edit/comment broadcasts, plus user-level indexing for instant
    access revocation across all open tabs.
    """

    def __init__(self) -> None:
        # room_key -> list of connection dicts
        self.rooms: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)

    async def connect(
        self,
        websocket: WebSocket,
        document_id: str,
        branch_id: str,
        matter_id: str,
        user: dict[str, Any],
    ) -> None:
        await websocket.accept()
        room_key = (document_id, branch_id)
        entry = {
            "ws": websocket,
            "user_id": user["id"],
            "user_name": user["name"],
            "matter_id": matter_id,
            "document_id": document_id,
            "branch_id": branch_id,
        }
        self.rooms[room_key].append(entry)
        await self.broadcast_presence(document_id, branch_id)

    def disconnect(self, websocket: WebSocket, document_id: str, branch_id: str) -> None:
        room_key = (document_id, branch_id)
        self.rooms[room_key] = [
            c for c in self.rooms[room_key] if c["ws"] is not websocket
        ]
        if not self.rooms[room_key]:
            self.rooms.pop(room_key, None)

    def get_presence(self, document_id: str, branch_id: str) -> list[dict[str, str]]:
        seen: dict[str, str] = {}
        for c in self.rooms.get((document_id, branch_id), []):
            seen[c["user_id"]] = c["user_name"]
        return [{"user_id": uid, "name": uname} for uid, uname in seen.items()]

    async def broadcast_presence(self, document_id: str, branch_id: str) -> None:
        payload = {
            "type": "presence",
            "document_id": document_id,
            "branch_id": branch_id,
            "online_users": self.get_presence(document_id, branch_id),
        }
        await self.broadcast_room(document_id, branch_id, payload)

    async def broadcast_room(
        self,
        document_id: str,
        branch_id: str,
        message: dict[str, Any],
    ) -> None:
        room_key = (document_id, branch_id)
        dead: list[dict[str, Any]] = []
        raw = json.dumps(message, ensure_ascii=False)
        for conn in list(self.rooms.get(room_key, [])):
            try:
                await conn["ws"].send_text(raw)
            except Exception:
                dead.append(conn)
        for d in dead:
            self.disconnect(d["ws"], document_id, branch_id)

    async def revoke_user_matter(self, user_id: str, matter_id: str) -> None:
        """
        Immediately notify and close all open WebSocket tabs for (user_id, matter_id)
        when Maya removes their access.
        """
        for room_key, conns in list(self.rooms.items()):
            for conn in list(conns):
                if conn["user_id"] == user_id and conn["matter_id"] == matter_id:
                    try:
                        await conn["ws"].send_text(
                            json.dumps(
                                {
                                    "type": "access_revoked",
                                    "matter_id": matter_id,
                                    "detail": "Your access to this case was removed.",
                                }
                            )
                        )
                        await conn["ws"].close(code=4003, reason="Access revoked")
                    except Exception:
                        pass
                    self.disconnect(conn["ws"], room_key[0], room_key[1])
            await self.broadcast_presence(room_key[0], room_key[1])


ws_manager = ConnectionManager()
