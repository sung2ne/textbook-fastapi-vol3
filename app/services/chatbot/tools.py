import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from sqlmodel import Session
from app.crud import chat as chat_crud
from app.crud import order as order_crud
from app.crud import product as product_crud
from app.database import engine
from app.models import OrderStatus, PaymentStatus
from app.redis import get_redis
from app.services.chatbot.intent import ORDER_NUMBER_PATTERN
from app.services.order_notification import order_notification
from app.services.order_validation import OrderAccessError, validate_order_cancellable
from app.services.shipping import FREE_SHIPPING_THRESHOLD, SHIPPING_FEE
from app.services.toss import cancel_payment
from app.templating import status_text
logger = logging.getLogger(__name__)


CONFIRM_PHRASE = "취소 확인"  # 고객이 이 말을 그대로 입력해야 취소가 실행된다


PENDING_TTL = 300             # 취소 확인을 기다리는 시간(초)


ORDER_NOT_FOUND = "해당 주문을 찾을 수 없습니다. 주문번호를 다시 확인해 주세요. (본인 주문만 조회할 수 있어요)"


CHATBOT_TOOLS = [
    {
        "name": "get_order_status",
        "description": "주문 상태와 주문 상품을 조회합니다. 주문번호가 필요합니다.",
        "parameters": {
            "type": "object",
            "properties": {
                "order_number": {
                    "type": "string",
                    "description": "주문번호 (예: 20261130-3F9A12BC)"
                }
            },
            "required": ["order_number"]
        }
    },
    {
        "name": "search_products",
        "description": "상품을 이름이나 설명으로 검색하고, 가격과 재고를 알려줍니다.",
        "parameters": {
            "type": "object",
            "properties": {
                "keyword": {
                    "type": "string",
                    "description": "검색 키워드"
                }
            },
            "required": ["keyword"]
        }
    },
    {
        "name": "cancel_order",
        "description": "주문 취소를 요청합니다. 바로 취소하지 않고, 고객이 '취소 확인'이라고 답해야 취소됩니다.",
        "parameters": {
            "type": "object",
            "properties": {
                "order_number": {
                    "type": "string",
                    "description": "취소할 주문번호"
                }
            },
            "required": ["order_number"]
        }
    },
    {
        "name": "request_agent",
        "description": "실제 상담원 연결을 요청합니다.",
        "parameters": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "description": "상담 요청 사유 (선택)"
                }
            },
            "required": []
        }
    },
    {
        "name": "get_shipping_info",
        "description": "배송비와 무료배송 기준을 안내합니다.",
        "parameters": {
            "type": "object",
            "properties": {},
            "required": []
        }
    }
]


TOOL_SCHEMAS = {t["name"]: t["parameters"] for t in CHATBOT_TOOLS}


def validate_tool_call(tool_name: str, args: object) -> dict | None:
    """도구 이름과 인자가 정의와 맞는지 확인한다. 맞으면 정리한 인자, 아니면 None.

    규칙이 고른 도구든 모델이 고른 도구든 같은 검사를 지난다.
    """
    schema = TOOL_SCHEMAS.get(tool_name)
    if schema is None or not isinstance(args, dict):
        return None

    clean = {}
    for key, value in args.items():
        # 정의에 없는 인자, 문자열이 아니거나 너무 긴 값은 거절한다
        if key not in schema["properties"] or not isinstance(value, str) or len(value) > 200:
            return None
        clean[key] = value.strip()

    if any(not clean.get(name) for name in schema["required"]):
        return None

    return clean


@dataclass
class ToolResult:
    """도구 실행 결과"""
    success: bool
    data: dict | None = None
    error: str | None = None


def _normalize_order_number(order_number: str) -> str | None:
    """주문번호 형식이 맞으면 대문자로 통일해 돌려준다"""
    match = ORDER_NUMBER_PATTERN.fullmatch(order_number.strip())
    return match.group(1).upper() if match else None


def _cancel_error(order) -> str | None:
    """취소할 수 없는 주문이면 이유, 가능하면 None (2권의 validate_order_cancellable 그대로)"""
    try:
        validate_order_cancellable(order)
    except OrderAccessError:
        return (
            f"현재 상태({status_text(order.status)})에서는 취소할 수 없습니다. "
            "반품이 필요하면 상담원에게 문의해 주세요."
        )
    return None


class ToolExecutor:
    """도구 실행기"""

    def __init__(self):
        self.tools: dict[str, Callable[..., Awaitable[ToolResult]]] = {
            "get_order_status": self.get_order_status,
            "search_products": self.search_products,
            "cancel_order": self.cancel_order,
            "request_agent": self.request_agent,
            "get_shipping_info": self.get_shipping_info,
        }

    async def execute(
        self,
        tool_name: str,
        args: dict,
        user_id: int
    ) -> dict:
        """도구 실행. 이름과 인자는 항상 먼저 검증한다"""
        tool_func = self.tools.get(tool_name)
        clean_args = validate_tool_call(tool_name, args)

        if tool_func is None or clean_args is None:
            return {"success": False, "error": "도구 호출 형식이 올바르지 않습니다."}

        try:
            result = await tool_func(user_id=user_id, **clean_args)
        except Exception as e:
            # 예외 문구에는 SQL이나 내부 값이 담길 수 있어 종류만 기록하고 고객에게는 주지 않는다
            logger.warning("도구 실행 실패 %s: %s", tool_name, type(e).__name__)
            return {"success": False, "error": "처리 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요."}

        return {
            "success": result.success,
            "data": result.data,
            "error": result.error
        }

    async def get_order_status(
        self,
        user_id: int,
        order_number: str
    ) -> ToolResult:
        """주문 상태 조회"""
        number = _normalize_order_number(order_number)
        if number is None:
            return ToolResult(success=False, error=ORDER_NOT_FOUND)

        with Session(engine) as session:
            order = order_crud.get_order_by_number(session, number)

            # 본인 주문인지 확인 (없는 주문과 같은 문구)
            if order is None or order.user_id != user_id:
                return ToolResult(success=False, error=ORDER_NOT_FOUND)

            # 세션이 열려 있는 동안 필요한 값을 모두 꺼낸다
            return ToolResult(
                success=True,
                data={
                    "order_number": order.order_number,
                    "status": order.status.value,
                    "status_label": status_text(order.status),
                    "final_price": order.final_price,
                    "shipping_fee": order.shipping_fee,
                    "ordered_at": order.created_at.isoformat(),
                    "cancellable": _cancel_error(order) is None,
                    "items": [
                        {
                            "name": item.product_name,
                            "quantity": item.quantity,
                            "price": item.product_price
                        }
                        for item in order.items
                    ]
                }
            )

    async def search_products(
        self,
        user_id: int,
        keyword: str
    ) -> ToolResult:
        """상품 검색"""
        with Session(engine) as session:
            products = product_crud.search_products(session, query=keyword, limit=5)

            data = {
                "products": [
                    {
                        "name": p.name,
                        "slug": p.slug,
                        "price": p.price,
                        "category": p.category.name if p.category else None,
                        "stock": p.stock,
                        "in_stock": p.stock > 0
                    }
                    for p in products
                ],
                "total": len(products)
            }

        if not products:
            data["message"] = "검색 결과가 없습니다."

        return ToolResult(success=True, data=data)

    async def cancel_order(
        self,
        user_id: int,
        order_number: str
    ) -> ToolResult:
        """주문 취소 요청. 취소를 실행하지 않는다.

        본인 주문이고 취소할 수 있는 상태인지 확인한 뒤, 고객의 확인을 기다리는 상태만 만든다.
        실제 취소는 handle_pending()이 고객이 확인 문구를 입력했을 때만 한다.
        """
        number = _normalize_order_number(order_number)
        if number is None:
            return ToolResult(success=False, error=ORDER_NOT_FOUND)

        with Session(engine) as session:
            order = order_crud.get_order_by_number(session, number)
            if order is None or order.user_id != user_id:
                return ToolResult(success=False, error=ORDER_NOT_FOUND)

            reason = _cancel_error(order)
            if reason:
                return ToolResult(success=False, error=reason)

            data = {
                "order_number": order.order_number,
                "status_label": status_text(order.status),
                "final_price": order.final_price
            }

        # 사용자별로 하나만 둔다. 5분 안에 확인하지 않으면 사라진다
        redis = await get_redis()
        await redis.set(f"chatbot:pending_cancel:{user_id}", number, ex=PENDING_TTL)

        data["needs_confirmation"] = True
        data["confirm_phrase"] = CONFIRM_PHRASE
        data["message"] = (
            f"주문 {number}을(를) 취소하려면 '{CONFIRM_PHRASE}'이라고 답해 주세요. "
            "다른 말을 하시면 취소 요청은 없던 일이 됩니다."
        )
        return ToolResult(success=True, data=data)

    async def handle_pending(self, user_id: int, message: str) -> str | None:
        """취소 확인을 기다리는 중이면 모델을 거치지 않고 코드가 직접 처리한다.

        확인 문구가 정확히 맞을 때만 취소하고, 다른 말이 오면 대기를 없앤다.
        대기가 없으면 None을 돌려주어 평소 흐름을 탄다.
        """
        redis = await get_redis()

        # 꺼내는 순간 지워서 한 번만 쓸 수 있게 한다
        order_number = await redis.getdel(f"chatbot:pending_cancel:{user_id}")
        if order_number is None or message.strip() != CONFIRM_PHRASE:
            return None

        result = await self._cancel_now(user_id, order_number)
        if not result.success:
            return result.error
        return result.data["message"]

    async def _cancel_now(self, user_id: int, order_number: str) -> ToolResult:
        """고객이 확인한 주문을 실제로 취소한다 (2권 POST /orders/{order_number}/cancel과 같은 순서)"""
        with Session(engine) as session:
            order = order_crud.get_order_by_number(session, order_number)

            # 접근 권한과 취소 가능 상태는 확인 시점에 다시 검사한다
            if order is None or order.user_id != user_id:
                return ToolResult(success=False, error=ORDER_NOT_FOUND)

            reason = _cancel_error(order)
            if reason:
                return ToolResult(success=False, error=reason)

            # 결제가 완료된 주문은 PG사 결제도 취소한다. 실패하면 주문도 취소하지 않는다
            payment = order.payment
            payment_cancelled = False
            if payment and payment.payment_key and payment.status == PaymentStatus.COMPLETED:
                result = await cancel_payment(payment.payment_key, "고객 요청에 의한 취소")

                if not result["success"]:
                    code = (result.get("error") or {}).get("code")
                    logger.warning("챗봇 결제 취소 실패: %s", code)
                    return ToolResult(
                        success=False,
                        error="결제 취소를 처리하지 못해 주문은 그대로 두었습니다. 상담원에게 문의해 주세요."
                    )

                payment.status = PaymentStatus.CANCELLED
                session.add(payment)
                payment_cancelled = True

            order_crud.cancel_order(session, order)

            if order.status != OrderStatus.CANCELLED:
                if payment_cancelled:
                    # 결제는 이미 취소됐으니 안내가 달라야 하고, 나중에 맞춰 볼 수 있게 주문번호를 남긴다
                    logger.error("결제 취소 뒤 주문 취소 실패: order_number=%s", order.order_number)
                    return ToolResult(
                        success=False,
                        error="결제는 취소했지만 주문 상태를 바꾸지 못했습니다. 상담원에게 문의해 주세요."
                    )
                return ToolResult(success=False, error="주문을 취소하지 못했습니다. 상담원에게 문의해 주세요.")

            # PART 05 Ch 04에서 알림을 붙인 취소 라우터와 같은 자리에서 알림을 보낸다
            await order_notification.on_status_changed(session, order)

            message = f"주문 {order.order_number}이(가) 취소되었습니다."
            if payment_cancelled:
                message += " 결제도 함께 취소했습니다."
            message += " 자세한 내용은 주문 상세에서 확인하실 수 있습니다."

            return ToolResult(
                success=True,
                data={
                    "order_number": order.order_number,
                    "payment_cancelled": payment_cancelled,
                    "message": message
                }
            )

    async def request_agent(
        self,
        user_id: int,
        reason: str = "일반 문의"
    ) -> ToolResult:
        """상담원 연결 요청 (PART 03의 상담 채팅방을 만든다)"""
        with Session(engine) as session:
            room = chat_crud.get_open_room(session, user_id)
            already_open = room is not None

            if room is None:
                room = chat_crud.create_chat_room(
                    session, user_id, title=f"[챗봇] {reason}"[:100]
                )

            data = {
                "room_id": room.id,
                "status": room.status.value,
                "already_open": already_open,
                "message": "상담원 연결을 요청했습니다. 상담원이 배정되면 채팅으로 이어집니다."
            }

        return ToolResult(success=True, data=data)

    async def get_shipping_info(self, user_id: int) -> ToolResult:
        """배송 정책 안내 (2권 shipping 서비스의 상수)"""
        return ToolResult(
            success=True,
            data={
                "free_shipping_threshold": FREE_SHIPPING_THRESHOLD,
                "shipping_fee": SHIPPING_FEE,
                "message": f"{FREE_SHIPPING_THRESHOLD:,}원 이상 무료배송, 그 미만은 {SHIPPING_FEE:,}원"
            }
        )
