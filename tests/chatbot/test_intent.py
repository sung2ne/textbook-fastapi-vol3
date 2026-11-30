import pytest

from app.services.chatbot.context import ConversationContext
from app.services.chatbot.intent import IntentClassifier, IntentType

ORDER = "20261130-3F9A12BC"


@pytest.fixture
def classifier():
    return IntentClassifier()


@pytest.mark.parametrize("message,expected", [
    # 규칙이 분류하는 문장
    (f"주문번호 {ORDER} 배송 어디까지 왔어요?", IntentType.ORDER_TRACKING),
    ("주문 취소하고 싶어요", IntentType.ORDER_CANCEL),
    ("반품하고 싶어요", IntentType.RETURN_POLICY),
    ("교환 가능한가요?", IntentType.EXCHANGE_POLICY),
    ("이 상품 재고 있나요?", IntentType.STOCK_CHECK),
    ("상담원 연결해주세요", IntentType.AGENT_REQUEST),
    ("안녕하세요", IntentType.GENERAL_CHAT),
    ("감사합니다", IntentType.GENERAL_CHAT),
    # 규칙이 잡으면 안 되는 문장 (AI에게 넘어가야 한다)
    ("사람들이 많이 사는 상품 추천해줘", None),
    ("전화번호 바꾸고 싶어요", None),
    ("에어팟 있어요?", None),
    ("배송비 얼마예요?", None),
])
def test_rule_based_classification(classifier, message, expected):
    result = classifier._classify_by_rules(message)

    if expected is None:
        assert result is None, message
    else:
        assert result is not None, message
        assert result.type == expected


@pytest.mark.parametrize("message,expected", [
    (f"주문번호 {ORDER} 확인해주세요", ORDER),
    (f"주문번호{ORDER.lower()}확인", ORDER),   # 소문자도, 한글에 붙어 있어도 찾는다
    ("12345678 배송 상태", None),             # 2권 주문번호 형식이 아니다
    (f"{ORDER}ABC 배송 상태", None),          # 뒤에 영숫자가 더 붙으면 다른 글자의 일부다
    ("주문 조회", None),
])
def test_extract_order_number(classifier, message, expected):
    assert classifier._extract_order_number(message) == expected


def fake_reply(ai, text):
    ai.classify_reply = text


@pytest.mark.asyncio
async def test_ai_classification_survives_nested_json_and_code_fence(classifier, fake_ai):
    """중첩 JSON(entities)과 코드 블록으로 감싼 응답도 읽는다"""
    fake_reply(fake_ai, '```json\n{"intent": "product_search", "confidence": 0.9, "entities": {"keyword": "에어팟"}}\n```')

    result = await classifier._classify_by_ai("에어팟 있어요?", None)

    assert result.type == IntentType.PRODUCT_SEARCH
    assert result.entities == {"keyword": "에어팟"}

    # 고객 메시지는 구분 기호로 감싸 보냈고, 분류는 저가 모델로 요청했다
    call = fake_ai.chat_calls[0]
    assert "<<<고객 메시지\n에어팟 있어요?\n고객 메시지>>>" in call["messages"][-1]["content"]
    assert call["small"] is True


@pytest.mark.parametrize("reply,expected_type,expected_confidence", [
    ('{"intent": "없는_의도", "confidence": 0.9}', IntentType.UNKNOWN, 0.5),   # 모르는 의도
    ("분류하지 못했습니다", IntentType.UNKNOWN, 0.5),                            # JSON이 아님
    ('{"intent": "general_chat", "confidence": 7}', IntentType.GENERAL_CHAT, 1.0),    # 범위 밖
    ('{"intent": "general_chat", "confidence": true}', IntentType.GENERAL_CHAT, 0.5),  # 숫자가 아님
])
@pytest.mark.asyncio
async def test_ai_classification_validates_output(classifier, fake_ai, reply, expected_type, expected_confidence):
    fake_reply(fake_ai, reply)

    result = await classifier._classify_by_ai("아무 말", None)

    assert result.type == expected_type
    assert result.confidence == expected_confidence


@pytest.mark.asyncio
async def test_ai_failure_becomes_unknown(classifier, monkeypatch):
    from app.services.ai import ai_service

    async def boom(*args, **kwargs):
        raise RuntimeError("공급자 오류")

    monkeypatch.setattr(ai_service, "chat", boom)

    result = await classifier._classify_by_ai("아무 말", None)

    assert result.type == IntentType.UNKNOWN


@pytest.mark.asyncio
async def test_order_number_comes_from_message_not_from_model(classifier, fake_ai):
    """모델이 다른 주문번호를 내놓아도 메시지에서 직접 뽑은 번호만 쓴다"""
    fake_reply(
        fake_ai,
        '{"intent": "order_status", "confidence": 0.95, "entities": {"order_number": "99999999-AAAAAAAA"}}'
    )

    intent = await classifier.classify(f"{ORDER} 어떻게 됐어요")

    assert intent.type == IntentType.ORDER_STATUS
    assert intent.tool_name == "get_order_status"
    assert intent.tool_args == {"order_number": ORDER}


@pytest.mark.asyncio
async def test_rule_result_also_gets_entities_and_tool(classifier, fake_ai):
    """규칙으로 분류한 의도도 엔티티 추출과 도구 매핑을 거친다"""
    intent = await classifier.classify(f"주문번호 {ORDER} 배송 어디까지 왔어요?")

    assert intent.type == IntentType.ORDER_TRACKING
    assert intent.requires_tool is True
    assert intent.tool_args == {"order_number": ORDER}
    assert fake_ai.chat_calls == []  # AI는 부르지 않았다


@pytest.mark.asyncio
async def test_last_order_number_is_reused_and_missing_entity_is_asked(classifier, fake_ai):
    # "취소"는 규칙의 확신(0.85)이 낮아 AI가 한 번 더 본다
    fake_reply(fake_ai, '{"intent": "order_cancel", "confidence": 0.9}')

    # 컨텍스트에 직전 주문번호가 있으면 그것으로 이어진다
    context = ConversationContext(user_id=1, session_id="s", metadata={"last_order_number": ORDER})
    intent = await classifier.classify("취소해줘", context)
    assert intent.type == IntentType.ORDER_CANCEL
    assert intent.tool_args == {"order_number": ORDER}

    # 없으면 되묻는다
    intent = await classifier.classify("취소해줘")
    assert intent.requires_tool is False
    assert "주문번호" in classifier.missing_entity_prompt(intent)
