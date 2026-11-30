from fastapi import Request
from sqlmodel import Session

from app.crud import user as user_crud
from app.database import engine
from app.services.session import get_session as get_user_session


def sse_event(event: str, data: str) -> str:
    """SSE 이벤트 하나. 여러 줄 데이터는 줄마다 data: 를 붙입니다."""
    lines = data.splitlines() or [""]

    return f"event: {event}\n" + "".join(f"data: {line}\n" for line in lines) + "\n"


def get_sse_user_id(request: Request) -> int | None:
    """로그인한 사용자 번호(비로그인이면 None). 확인에만 세션을 잠깐 쓰고 바로 닫습니다."""
    data = get_user_session(request)
    user_id = data.get("user_id") if data else None
    if not user_id:
        return None

    with Session(engine) as session:
        user = user_crud.get_user(session, user_id)

        return user.id if user and user.is_active else None


SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "X-Accel-Buffering": "no"  # nginx가 응답을 모아서 보내지 않게 한다(PART 12)
}
