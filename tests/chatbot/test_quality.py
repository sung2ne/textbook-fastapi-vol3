import os
import uuid

import pytest

from app.services.chatbot.service import ChatBotService

pytestmark = pytest.mark.skipif(
    os.getenv("RUN_LIVE_AI_TESTS") != "1",
    reason="실제 AI를 부르는 테스트입니다. RUN_LIVE_AI_TESTS=1 로 켭니다."
)

TEST_CASES = [
    {
        "name": "친절한 인사",
        "input": "안녕하세요",
        "criteria": {"contains_greeting": True, "max_length": 200}
    },
    {
        "name": "주문 조회 안내",
        "input": "주문 상태 알려줘",
        "criteria": {"asks_order_number": True}
    },
]


@pytest.mark.asyncio
@pytest.mark.parametrize("test_case", TEST_CASES, ids=[t["name"] for t in TEST_CASES])
async def test_response_quality(test_case, monkeypatch):
    monkeypatch.setattr(
        "app.services.chatbot.service.enrich_context_with_user_info", lambda context: None
    )
    service = ChatBotService()

    response = await service.chat(
        user_id=1,
        message=test_case["input"],
        session_id=f"quality_{uuid.uuid4().hex}"
    )

    content = response.content
    criteria = test_case["criteria"]

    if "max_length" in criteria:
        assert len(content) <= criteria["max_length"]

    if criteria.get("contains_greeting"):
        assert any(g in content for g in ["안녕", "반갑", "환영"])

    if criteria.get("asks_order_number"):
        assert "주문번호" in content
