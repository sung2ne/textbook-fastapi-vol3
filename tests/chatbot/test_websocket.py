import time

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import settings
from app.main import app
from app.services.ws_auth import WSUser

ORIGIN = {"origin": "http://localhost:8000"}


@pytest.fixture
def user_id():
    return int(time.time() * 1000)  # 실행마다 다른 사용자 번호 (하루 호출 횟수가 겹치지 않게)


@pytest.fixture
def client(monkeypatch, user_id, fake_ai, no_db_enrich):
    async def fake_get_ws_user(websocket):
        return WSUser(id=user_id, name="테스터", is_admin=False)

    monkeypatch.setattr("app.routers.ws.get_ws_user", fake_get_ws_user)

    with TestClient(app) as test_client:
        yield test_client


def receive_until_end(ws):
    """stream_end가 올 때까지 받은 이벤트 목록"""
    events = []
    while True:
        event = ws.receive_json()
        events.append(event)
        if event["type"] == "stream_end":
            return events


def test_welcome_and_streaming(client, fake_ai):
    with client.websocket_connect("/ws/chatbot") as ws:
        assert ws.receive_json()["type"] == "welcome"

        ws.send_json({"type": "message", "message": "안녕하세요"})
        events = receive_until_end(ws)

        types = [e["type"] for e in events]
        assert types[0] == "stream_start" and types[-1] == "stream_end"
        assert "".join(e["content"] for e in events if e["type"] == "stream_chunk") == "가짜 스트림 응답입니다."


def test_bad_frames_get_error_events(client):
    with client.websocket_connect("/ws/chatbot") as ws:
        ws.receive_json()

        ws.send_text("이건 JSON이 아닙니다")
        assert ws.receive_json()["type"] == "error"

        ws.send_json({"type": "hack"})
        assert ws.receive_json()["type"] == "error"

        ws.send_json({"type": "message", "message": "가" * (settings.AI_MAX_INPUT_CHARS + 1)})
        assert "자 이하" in ws.receive_json()["message"]


def test_daily_quota_stops_before_ai_call(client, fake_ai, monkeypatch):
    monkeypatch.setattr(settings, "AI_DAILY_LIMIT_PER_USER", 1)

    with client.websocket_connect("/ws/chatbot") as ws:
        ws.receive_json()

        ws.send_json({"type": "message", "message": "안녕하세요"})
        receive_until_end(ws)

        ws.send_json({"type": "message", "message": "안녕하세요"})
        event = ws.receive_json()

        assert event["type"] == "error" and "횟수" in event["message"]
        assert len(fake_ai.stream_calls) == 1  # 두 번째 질문은 AI까지 가지 않았다


def test_cancel_stops_the_stream(client, fake_ai):
    fake_ai.stream_pieces = ["조각 "] * 200
    fake_ai.stream_delay = 0.05

    with client.websocket_connect("/ws/chatbot") as ws:
        ws.receive_json()
        ws.send_json({"type": "message", "message": "안녕하세요"})

        assert ws.receive_json()["type"] == "stream_start"
        assert ws.receive_json()["type"] == "stream_chunk"

        ws.send_json({"type": "cancel"})
        events = receive_until_end(ws)  # 200개를 다 받지 않고 stream_end로 끝난다

        assert len([e for e in events if e["type"] == "stream_chunk"]) < 50


def test_ai_error_is_reported_without_internal_message(client, monkeypatch):
    from app.services.ai import ai_service

    async def broken_stream(messages, provider=None, **kwargs):
        raise RuntimeError("sk-secret-key-1234 가 거절되었습니다")
        yield  # 제너레이터로 만들기 위한 줄

    monkeypatch.setattr(ai_service, "stream", broken_stream)

    with client.websocket_connect("/ws/chatbot") as ws:
        ws.receive_json()
        ws.send_json({"type": "message", "message": "안녕하세요"})
        events = receive_until_end(ws)

        error = next(e for e in events if e["type"] == "error")
        assert "sk-secret" not in error["message"]


def test_real_get_ws_user_rejects_missing_origin_and_login():
    # 가짜를 쓰지 않는 두 경우: 출처 없음(4403), 로그인 쿠키 없음(4401)
    with TestClient(app) as test_client:
        with test_client.websocket_connect("/ws/chatbot") as ws:
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 4403

        with test_client.websocket_connect("/ws/chatbot", headers=ORIGIN) as ws:
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 4401
