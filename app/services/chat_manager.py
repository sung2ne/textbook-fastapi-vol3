from dataclasses import dataclass, field
from datetime import datetime
from fastapi import WebSocket
import json
from functools import partial
from app.services.channels import Channels
from app.services.pubsub_manager import pubsub_manager
from app.redis import publish


@dataclass
class ChatConnection:
    """채팅 연결 정보"""
    websocket: WebSocket
    user_id: int
    user_name: str
    room_id: int
    connected_at: datetime = field(default_factory=datetime.now)


class ChatConnectionManager:
    """채팅 WebSocket 연결 관리자 (Redis Pub/Sub으로 여러 서버가 메시지를 주고받는다)"""

    def __init__(self):
        # 이 서버에 연결된 방별 연결: {room_id: [ChatConnection, ...]}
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

        # 이 방의 채널을 아직 구독하지 않았다면 구독을 시작한다 (이미 구독 중이면 그대로 둔다)
        try:
            await pubsub_manager.subscribe(
                Channels.chat_room(room_id),
                partial(self._on_redis_message, room_id)
            )
        except Exception:
            self.disconnect(room_id, conn)
            raise
        return conn

    def disconnect(self, room_id: int, conn: ChatConnection):
        """연결 해제 (같은 사용자의 다른 연결은 남긴다)"""
        connections = self.rooms.get(room_id)
        if connections and conn in connections:
            connections.remove(conn)
            if not connections:
                del self.rooms[room_id]  # 빈 방 정리
                # 이 서버에 방의 마지막 연결이 사라졌으므로 구독을 끝낸다
                pubsub_manager.unsubscribe(Channels.chat_room(room_id))

    async def _on_redis_message(self, room_id: int, data: dict):
        """Redis에서 받은 메시지를 이 서버의 클라이언트들에게 전달"""
        await self._local_broadcast(room_id, data["message"], data["exclude_user"])

    async def _local_broadcast(
        self,
        room_id: int,
        message: dict,
        exclude_user: int | None = None
    ):
        """이 서버의 클라이언트들에게만 전송"""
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
        """Redis를 통해 모든 서버(이 서버 포함)에 방송"""
        # 제외할 사용자는 메시지 바깥에 함께 실어 보낸다 (클라이언트에게는 가지 않는다)
        envelope = {"message": message, "exclude_user": exclude_user}
        await publish(
            Channels.chat_room(room_id),
            json.dumps(envelope, ensure_ascii=False)
        )

    def get_room_users(self, room_id: int) -> list[dict]:
        """방의 접속 중인 사용자 목록 (이 서버 기준, 탭이 여러 개여도 한 번씩)"""
        users = {}
        for conn in self.rooms.get(room_id, []):
            users[conn.user_id] = conn.user_name
        return [
            {"user_id": user_id, "user_name": name}
            for user_id, name in users.items()
        ]

    def is_user_online(self, room_id: int, user_id: int) -> bool:
        """이 서버에서 사용자 접속 여부"""
        return any(c.user_id == user_id for c in self.rooms.get(room_id, []))


# 전역 인스턴스
chat_manager = ChatConnectionManager()
