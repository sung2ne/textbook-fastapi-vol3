import json
import time
from collections import deque

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect

from app.schemas.chat import WSMessageType

MAX_EVENT_SIZE = 8192       # 한 프레임(JSON 한 건)의 글자 수 상한
MAX_MESSAGE_LENGTH = 1000   # 채팅 메시지 본문의 글자 수 상한


async def read_event(websocket: WebSocket) -> dict | None:
    """텍스트 프레임 하나를 JSON 객체로 읽는다. 형식이 틀리면 None"""
    message = await websocket.receive()
    if message["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(message.get("code", 1000))

    raw = message.get("text")
    if raw is None or len(raw) > MAX_EVENT_SIZE:  # 바이너리 프레임이거나 너무 큼
        return None
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


async def send_error(websocket: WebSocket, message: str) -> None:
    """잘못된 요청을 알린다 (연결은 유지)"""
    await websocket.send_json({"type": WSMessageType.ERROR.value, "message": message})


class RateLimit:
    """최근 per_seconds 초 안에 max_events 건까지만 허용한다."""

    def __init__(self, max_events: int = 30, per_seconds: float = 10):
        self.max_events = max_events
        self.per_seconds = per_seconds
        self.times: deque[float] = deque()

    def allow(self) -> bool:
        now = time.monotonic()
        while self.times and now - self.times[0] > self.per_seconds:
            self.times.popleft()
        if len(self.times) >= self.max_events:
            return False
        self.times.append(now)
        return True
