from dataclasses import dataclass, field
from datetime import datetime
from fastapi import WebSocket


@dataclass
class ChatConnection:
    """채팅 연결 정보"""
    websocket: WebSocket
    user_id: int
    user_name: str
    room_id: int
    connected_at: datetime = field(default_factory=datetime.now)


class ChatConnectionManager:
    """채팅 WebSocket 연결 관리자"""

    def __init__(self):
        # 방별 연결: {room_id: [ChatConnection, ...]}
        self.rooms: dict[int, list[ChatConnection]] = {}

    async def connect(
        self,
        websocket: WebSocket,
        room_id: int,
        user_id: int,
        user_name: str
    ) -> ChatConnection:
        """채팅방 연결 (연결을 수락하고 방에 넣는다)"""
        await websocket.accept()

        conn = ChatConnection(
            websocket=websocket,
            user_id=user_id,
            user_name=user_name,
            room_id=room_id
        )
        self.rooms.setdefault(room_id, []).append(conn)
        return conn

    def disconnect(self, room_id: int, conn: ChatConnection):
        """연결 해제 (같은 사용자의 다른 연결은 남긴다)"""
        connections = self.rooms.get(room_id)
        if connections and conn in connections:
            connections.remove(conn)
            if not connections:
                del self.rooms[room_id]  # 빈 방 정리

    async def send_to_user(self, room_id: int, user_id: int, message: dict):
        """특정 사용자의 모든 연결에 전송"""
        for conn in list(self.rooms.get(room_id, [])):
            if conn.user_id == user_id:
                try:
                    await conn.websocket.send_json(message)
                except Exception:
                    self.disconnect(room_id, conn)

    async def broadcast_to_room(
        self,
        room_id: int,
        message: dict,
        exclude_user: int | None = None
    ):
        """방 전체에 전송"""
        dead = []
        # 보내는 동안 목록이 바뀔 수 있으므로 복사본을 돈다
        for conn in list(self.rooms.get(room_id, [])):
            if conn.user_id == exclude_user:
                continue
            try:
                await conn.websocket.send_json(message)
            except Exception:
                dead.append(conn)  # 끊어진 연결

        for conn in dead:
            self.disconnect(room_id, conn)

    def get_room_users(self, room_id: int) -> list[dict]:
        """방의 접속 중인 사용자 목록 (탭이 여러 개여도 한 번씩)"""
        users = {}
        for conn in self.rooms.get(room_id, []):
            users[conn.user_id] = conn.user_name
        return [
            {"user_id": user_id, "user_name": name}
            for user_id, name in users.items()
        ]

    def is_user_online(self, room_id: int, user_id: int) -> bool:
        """사용자 접속 여부"""
        return any(c.user_id == user_id for c in self.rooms.get(room_id, []))


# 전역 인스턴스
chat_manager = ChatConnectionManager()
