from dataclasses import dataclass, field
from enum import Enum
import json
import logging
import re
from app.services.ai import ai_service
from app.services.ai.guard import UNTRUSTED_RULE, wrap_untrusted
from app.services.chatbot.context import ConversationContext
from app.services.chatbot.prompts import INTENT_CLASSIFICATION_PROMPT


class IntentType(str, Enum):
    """의도 유형"""
    # 주문 관련
    ORDER_STATUS = "order_status"           # 주문 상태 조회
    ORDER_TRACKING = "order_tracking"       # 배송 추적
    ORDER_CANCEL = "order_cancel"           # 주문 취소

    # 상품 관련
    PRODUCT_SEARCH = "product_search"       # 상품 검색
    PRODUCT_INFO = "product_info"           # 상품 정보
    STOCK_CHECK = "stock_check"             # 재고 확인

    # 정책 문의
    RETURN_POLICY = "return_policy"         # 반품 정책
    EXCHANGE_POLICY = "exchange_policy"     # 교환 정책
    SHIPPING_INFO = "shipping_info"         # 배송 정보

    # 기타
    GENERAL_CHAT = "general_chat"           # 일반 대화
    AGENT_REQUEST = "agent_request"         # 상담원 연결 요청
    UNKNOWN = "unknown"                     # 알 수 없음


@dataclass
class Intent:
    """분류된 의도"""
    type: IntentType
    confidence: float = 1.0
    requires_tool: bool = False
    tool_name: str | None = None
    tool_args: dict = field(default_factory=dict)
    entities: dict = field(default_factory=dict)  # 추출된 엔티티 (주문번호 등)



logger = logging.getLogger(__name__)


ORDER_NUMBER_PATTERN = re.compile(r"(?<![0-9A-Za-z])(\d{8}-[0-9A-Fa-f]{8})(?![0-9A-Za-z])")


ORDER_INTENTS = (IntentType.ORDER_STATUS, IntentType.ORDER_TRACKING, IntentType.ORDER_CANCEL)


PRODUCT_INTENTS = (IntentType.PRODUCT_SEARCH, IntentType.PRODUCT_INFO, IntentType.STOCK_CHECK)


INTENT_TOOL_MAP = {
    IntentType.ORDER_STATUS: ("get_order_status", ["order_number"]),
    IntentType.ORDER_TRACKING: ("get_order_status", ["order_number"]),
    IntentType.ORDER_CANCEL: ("cancel_order", ["order_number"]),
    IntentType.PRODUCT_SEARCH: ("search_products", ["keyword"]),
    IntentType.PRODUCT_INFO: ("search_products", ["keyword"]),
    IntentType.STOCK_CHECK: ("search_products", ["keyword"]),
    IntentType.SHIPPING_INFO: ("get_shipping_info", []),
    IntentType.AGENT_REQUEST: ("request_agent", []),
}


MISSING_ENTITY_PROMPTS = {
    IntentType.ORDER_STATUS: ("order_number", "주문번호를 알려주세요. (예: 20261130-3F9A12BC)"),
    IntentType.ORDER_TRACKING: ("order_number", "주문번호를 알려주세요. (예: 20261130-3F9A12BC)"),
    IntentType.ORDER_CANCEL: ("order_number", "취소할 주문번호를 알려주세요. (예: 20261130-3F9A12BC)"),
    IntentType.PRODUCT_SEARCH: ("keyword", "어떤 상품을 찾으시나요?"),
    IntentType.PRODUCT_INFO: ("keyword", "어떤 상품이 궁금하세요?"),
    IntentType.STOCK_CHECK: ("keyword", "어떤 상품의 재고를 확인할까요?"),
}


class IntentClassifier:
    """의도 분류기"""

    async def classify(
        self,
        message: str,
        context: ConversationContext | None = None
    ) -> Intent:
        """메시지 의도 분류"""

        # 1. 규칙 기반 빠른 분류. 확신이 낮으면 AI에게 맡긴다
        intent = self._classify_by_rules(message)
        if intent is None or intent.confidence < 0.9:
            intent = await self._classify_by_ai(message, context)

        # 2. 엔티티 추출 (규칙으로 분류했든 AI로 분류했든 같은 길을 지난다)
        intent.entities = self._extract_entities(message, intent)

        # 3. 주문번호가 없으면 직전에 조회한 주문번호를 쓴다
        if (
            intent.type in ORDER_INTENTS
            and "order_number" not in intent.entities
            and context is not None
        ):
            last_order = context.metadata.get("last_order_number")
            if last_order:
                intent.entities["order_number"] = last_order

        # 4. 도구 매핑
        self._map_tool(intent)

        return intent

    def _classify_by_rules(self, message: str) -> Intent | None:
        """규칙 기반 분류 (빠른 처리). '사람', '전화'처럼 흔한 낱말은 쓰지 않는다"""
        text = message.lower()

        # 상담원 연결 요청
        if any(kw in text for kw in ["상담원", "상담사", "직원 연결", "사람이랑", "사람과 통화"]):
            return Intent(type=IntentType.AGENT_REQUEST, confidence=0.95)

        # 주문번호가 있는 배송 문의
        if any(kw in text for kw in ["배송", "언제 와", "어디까지"]):
            if self._extract_order_number(message):
                return Intent(type=IntentType.ORDER_TRACKING, confidence=0.9)

        # 취소 요청 (확신이 낮아 AI가 한 번 더 본다)
        if "취소" in text:
            return Intent(type=IntentType.ORDER_CANCEL, confidence=0.85)

        # 반품/교환 정책
        if any(kw in text for kw in ["반품", "환불"]):
            return Intent(type=IntentType.RETURN_POLICY, confidence=0.9)

        if "교환" in text:
            return Intent(type=IntentType.EXCHANGE_POLICY, confidence=0.9)

        # 재고 확인
        if any(kw in text for kw in ["재고", "품절"]):
            return Intent(type=IntentType.STOCK_CHECK, confidence=0.85)

        # 인사 (일반 대화)
        if any(kw in text for kw in ["안녕", "반가워", "고마워", "감사"]):
            return Intent(type=IntentType.GENERAL_CHAT, confidence=0.95)

        return None

    async def _classify_by_ai(
        self,
        message: str,
        context: ConversationContext | None
    ) -> Intent:
        """AI 기반 분류"""

        # 고객 메시지는 구분 기호로 감싸 프롬프트의 지시와 섞이지 않게 한다
        prompt = INTENT_CLASSIFICATION_PROMPT.replace(
            "{message}", wrap_untrusted("고객 메시지", message)
        )

        # 컨텍스트가 있으면 이전 대화 3개를 함께 보낸다
        messages = []
        if context and context.messages:
            messages.extend(context.get_messages_for_ai(limit=3))
        messages.append({"role": "user", "content": prompt})

        try:
            # 분류는 저가 모델(small=True)로 충분하다. 추론에 쓰이는 토큰이 max_tokens에 들어가므로 넉넉히 잡는다
            response = await ai_service.chat(
                messages=messages,
                system=UNTRUSTED_RULE,
                small=True,
                max_tokens=300
            )
            return self._to_intent(self._parse_ai_response(response.content))

        except Exception as e:
            # 키나 메시지 내용이 로그에 남지 않도록 오류 종류만 기록한다
            logger.warning("AI 분류 실패: %s", type(e).__name__)
            return Intent(type=IntentType.UNKNOWN, confidence=0.5)

    def _parse_ai_response(self, response: str) -> dict:
        """AI 응답에서 JSON 객체 추출"""
        # 중첩된 중괄호는 정규식으로 잡을 수 없다. 첫 '{'부터 마지막 '}'까지를 읽는다
        start = response.find("{")
        end = response.rfind("}")
        if start == -1 or end <= start:
            return {}

        try:
            result = json.loads(response[start:end + 1])
        except json.JSONDecodeError:
            return {}

        return result if isinstance(result, dict) else {}

    def _to_intent(self, result: dict) -> Intent:
        """모델이 만든 값은 믿지 않고 하나씩 검증해서 Intent로 만든다"""
        try:
            intent_type = IntentType(result.get("intent"))
        except ValueError:
            return Intent(type=IntentType.UNKNOWN, confidence=0.5)

        confidence = result.get("confidence")
        if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
            confidence = 0.5
        confidence = min(max(float(confidence), 0.0), 1.0)

        entities = {}
        raw = result.get("entities")
        if isinstance(raw, dict) and isinstance(raw.get("keyword"), str):
            keyword = raw["keyword"].strip()[:50]
            if keyword:
                entities["keyword"] = keyword

        return Intent(type=intent_type, confidence=confidence, entities=entities)

    def _extract_entities(self, message: str, intent: Intent) -> dict:
        """엔티티 추출"""
        entities = {}

        # 주문번호는 모델이 돌려준 값이 아니라 메시지에서 정규식으로 직접 뽑는다
        if intent.type in ORDER_INTENTS:
            order_number = self._extract_order_number(message)
            if order_number:
                entities["order_number"] = order_number

        # 상품 검색어: AI가 뽑은 값(검증을 마친 것), 없으면 따옴표로 감싼 말
        if intent.type in PRODUCT_INTENTS:
            keyword = intent.entities.get("keyword")
            if not keyword:
                quoted = re.search(r'["\']([^"\']+)["\']', message)
                if quoted:
                    keyword = quoted.group(1).strip()[:50]
            if keyword:
                entities["keyword"] = keyword

        return entities

    def _extract_order_number(self, message: str) -> str | None:
        """주문번호 추출 (대문자로 통일)"""
        match = ORDER_NUMBER_PATTERN.search(message)
        if match:
            return match.group(1).upper()
        return None

    def _map_tool(self, intent: Intent):
        """의도에 맞는 도구 매핑"""
        if intent.type in INTENT_TOOL_MAP:
            tool_name, required_args = INTENT_TOOL_MAP[intent.type]

            # 필수 인자가 모두 있어야 도구를 부른다
            if all(arg in intent.entities for arg in required_args):
                intent.requires_tool = True
                intent.tool_name = tool_name
                intent.tool_args = {
                    k: v for k, v in intent.entities.items()
                    if k in required_args
                }

    def missing_entity_prompt(self, intent: Intent) -> str | None:
        """필수 엔티티가 빠졌으면 되물을 말, 아니면 None"""
        needed = MISSING_ENTITY_PROMPTS.get(intent.type)
        if needed and needed[0] not in intent.entities:
            return needed[1]
        return None
