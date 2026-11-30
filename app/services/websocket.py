from fastapi import WebSocket
from dataclasses import dataclass


@dataclass
class Connection:
    """연결 정보"""
    websocket: WebSocket
    user_id: str


class ConnectionManager:
    """사용자 정보가 있는 연결 관리자"""

    def __init__(self):
        # 방별 연결: {room_id: [Connection, ...]}
        self.rooms: dict[str, list[Connection]] = {}

    async def connect(
        self,
        websocket: WebSocket,
        room_id: str,
        user_id: str
    ) -> Connection:
        """연결 추가"""
        await websocket.accept()

        conn = Connection(websocket=websocket, user_id=user_id)
        self.rooms.setdefault(room_id, []).append(conn)
        return conn

    def disconnect(self, room_id: str, conn: Connection):
        """연결 제거 (같은 사용자의 다른 연결은 남깁니다)"""
        connections = self.rooms.get(room_id)
        if connections and conn in connections:
            connections.remove(conn)
            if not connections:
                del self.rooms[room_id]

    async def send_to_user(self, message: str, user_id: str):
        """특정 사용자의 모든 연결에 전송"""
        for room_id in list(self.rooms):
            for conn in list(self.rooms.get(room_id, [])):
                if conn.user_id == user_id:
                    try:
                        await conn.websocket.send_text(message)
                    except Exception:
                        self.disconnect(room_id, conn)

    async def broadcast_to_room(
        self,
        message: str,
        room_id: str,
        exclude_user: str | None = None
    ):
        """방에 전송 (특정 사용자 제외 가능)"""
        dead = []
        # 보내는 동안 목록이 바뀔 수 있으므로 복사본을 돕니다
        for conn in list(self.rooms.get(room_id, [])):
            if conn.user_id == exclude_user:
                continue
            try:
                await conn.websocket.send_text(message)
            except Exception:
                dead.append(conn)  # 비정상 종료된 연결

        for conn in dead:
            self.disconnect(room_id, conn)

    def get_room_users(self, room_id: str) -> list[str]:
        """방의 사용자 목록"""
        return [c.user_id for c in self.rooms.get(room_id, [])]


# 전역 인스턴스
manager = ConnectionManager()
