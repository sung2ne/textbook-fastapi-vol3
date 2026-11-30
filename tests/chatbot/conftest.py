import asyncio
from types import SimpleNamespace

import pytest
import pytest_asyncio

from app.redis import close_redis
from app.services.ai import ai_service


@pytest_asyncio.fixture(autouse=True)
async def reset_redis_client():
    """테스트가 끝날 때마다 전역 Redis 클라이언트를 닫는다 (테스트마다 이벤트 루프가 새로 생긴다)"""
    yield
    await close_redis()


@pytest.fixture
def fake_ai(monkeypatch):
    """ai_service를 가짜로 바꾼다. 실제 AI도 모의 서버도 부르지 않는다"""
    ai = SimpleNamespace(
        chat_calls=[],
        stream_calls=[],
        classify_reply=None,           # 분류 요청에 줄 JSON 문자열
        chat_reply="가짜 응답입니다.",   # 일반 요청에 줄 글
        stream_pieces=["가짜 ", "스트림 ", "응답입니다."],
        stream_delay=0.0,
    )

    async def chat(messages, provider=None, **kwargs):
        ai.chat_calls.append({"messages": messages, **kwargs})
        # 분류 프롬프트를 알아보고 분류용 응답을 준다
        if ai.classify_reply is not None and "의도를 분류" in messages[-1]["content"]:
            return SimpleNamespace(content=ai.classify_reply)
        return SimpleNamespace(content=ai.chat_reply)

    async def stream(messages, provider=None, **kwargs):
        ai.stream_calls.append({"messages": messages, **kwargs})
        for piece in ai.stream_pieces:
            await asyncio.sleep(ai.stream_delay)
            yield piece

    monkeypatch.setattr(ai_service, "chat", chat)
    monkeypatch.setattr(ai_service, "stream", stream)
    return ai


@pytest.fixture
def no_db_enrich(monkeypatch):
    """고객 정보를 DB에서 읽는 단계를 건너뛴다 (서비스 흐름만 시험할 때)"""
    monkeypatch.setattr(
        "app.services.chatbot.service.enrich_context_with_user_info",
        lambda context: None
    )


@pytest.fixture(autouse=True)
def skip_chat_log(monkeypatch):
    """서비스 시험이 개발 DB에 대화 로그를 쌓지 않게 한다"""
    async def no_log(*args, **kwargs):
        return None

    monkeypatch.setattr("app.services.chatbot.logger.chat_logger.log", no_log)
