from dataclasses import dataclass, field
from enum import Enum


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
