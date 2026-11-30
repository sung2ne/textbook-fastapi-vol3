from dataclasses import dataclass

from fastapi import WebSocket
from sqlmodel import Session

from app.config import settings
from app.database import engine
from app.dependencies import get_current_user_optional
from app.models import UserRole

# 닫기 코드 (4000번대는 애플리케이션이 정해 쓰는 범위)
WS_UNAUTHORIZED = 4401
WS_FORBIDDEN = 4403
WS_NOT_FOUND = 4404


@dataclass(frozen=True)
class WSUser:
    """연결이 끝날 때까지 들고 있는 사용자 정보 (DB 세션과 무관한 값만)"""
    id: int
    name: str
    is_admin: bool


async def ws_reject(websocket: WebSocket, code: int, reason: str) -> None:
    """연결 거절: 먼저 수락해야 코드와 이유가 클라이언트에 전달된다 (reason은 123바이트까지)"""
    await websocket.accept()
    await websocket.close(code=code, reason=reason)


async def get_ws_user(websocket: WebSocket) -> WSUser | None:
    """로그인 쿠키로 접속한 사용자를 확인한다. 실패하면 연결을 거절하고 None.

    성공하면 연결을 아직 수락하지 않은 상태로 돌려준다(수락은 ChatConnectionManager.connect가 한다).
    """
    # 브라우저는 항상 Origin을 보낸다. 없거나 허용 목록에 없으면 거절
    if websocket.headers.get("origin") not in settings.CORS_ORIGINS:
        await ws_reject(websocket, WS_FORBIDDEN, "허용되지 않은 출처입니다")
        return None

    # 2권의 사용자 확인 함수를 그대로 쓴다. DB 세션은 이 블록 안에서만 연다
    with Session(engine) as db:
        user = await get_current_user_optional(websocket, db)
        info = WSUser(user.id, user.name, user.role == UserRole.ADMIN) if user else None

    if info is None:
        await ws_reject(websocket, WS_UNAUTHORIZED, "로그인이 필요합니다")
    return info
