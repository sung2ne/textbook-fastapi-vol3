from dataclasses import dataclass, field
from datetime import datetime
from functools import partial

from fastapi import WebSocket

from app.services.channels import Channels
from app.services.pubsub_manager import pubsub_manager


@dataclass
class NotificationConnection:
    """알림 연결 정보"""
    websocket: WebSocket
    user_id: int
    connected_at: datetime = field(default_factory=datetime.now)


class NotificationConnectionManager:
    """알림 WebSocket 연결 관리자"""

    def __init__(self):
        # 이 서버에 연결된 사용자별 연결: {user_id: [NotificationConnection, ...]}
        self.connections: dict[int, list[NotificationConnection]] = {}

    async def connect(
        self,
        websocket: WebSocket,
        user_id: int
    ) -> NotificationConnection:
        """알림 연결 (연결을 수락하고 목록에 넣는다)"""
        await websocket.accept()

        conn = NotificationConnection(websocket=websocket, user_id=user_id)
        self.connections.setdefault(user_id, []).append(conn)

        # 이 사용자의 알림 채널을 아직 구독하지 않았다면 구독을 시작한다
        try:
            await pubsub_manager.subscribe(
                Channels.user_notification(user_id),
                partial(self._send_to_user, user_id)
            )
        except Exception:
            self.disconnect(user_id, conn)
            raise

        return conn

    def disconnect(self, user_id: int, conn: NotificationConnection):
        """연결 해제 (같은 사용자의 다른 연결은 남긴다)"""
        connections = self.connections.get(user_id)
        if connections and conn in connections:
            connections.remove(conn)
            if not connections:
                del self.connections[user_id]
                # 이 서버에 이 사용자의 마지막 연결이 사라졌으므로 구독을 끝낸다
                pubsub_manager.unsubscribe(Channels.user_notification(user_id))

    async def _send_to_user(self, user_id: int, data: dict):
        """Redis에서 받은 알림을 이 서버에 연결된 사용자의 모든 연결로 전송"""
        dead = []
        for conn in list(self.connections.get(user_id, [])):
            try:
                await conn.websocket.send_json(data)
            except Exception:
                dead.append(conn)

        for conn in dead:
            self.disconnect(user_id, conn)

    def is_user_online(self, user_id: int) -> bool:
        """이 서버에서 사용자 접속 여부"""
        return bool(self.connections.get(user_id))


# 전역 인스턴스
notification_manager = NotificationConnectionManager()
