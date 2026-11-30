import base64
from urllib.parse import quote

import httpx

from app.config import settings
from app.models import PaymentMethod

TOSS_API_URL = "https://api.tosspayments.com/v1"

# 토스페이먼츠가 돌려주는 method는 한글입니다.
# PaymentMethod에 없는 수단(간편결제, 상품권 등)은 get()이 None을 돌려주고 payments.method에는 NULL이 저장됩니다.
PAYMENT_METHOD_MAP = {
    "카드": PaymentMethod.CARD,
    "계좌이체": PaymentMethod.TRANSFER,
    "가상계좌": PaymentMethod.VIRTUAL,
    "휴대폰": PaymentMethod.PHONE,
}

def get_auth_header(idempotency_key: str | None = None) -> dict:
    """인증 헤더 생성"""
    credentials = f"{settings.TOSS_SECRET_KEY}:"
    encoded = base64.b64encode(credentials.encode()).decode()
    headers = {
        "Authorization": f"Basic {encoded}",
        "Content-Type": "application/json"
    }
    if idempotency_key:
        # 같은 키로 다시 요청하면 처음 요청의 결과를 돌려줍니다 (타임아웃 뒤 안전하게 다시 요청하기 위한 헤더)
        headers["Idempotency-Key"] = idempotency_key
    return headers

async def request_toss(
    method: str,
    path: str,
    idempotency_key: str | None = None,
    payload: dict | None = None
) -> dict:
    """토스페이먼츠 API 호출. 항상 {"success": True, "data": ...} 또는 {"success": False, "error": ...}를 돌려줍니다."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.request(
                method,
                f"{TOSS_API_URL}{path}",
                headers=get_auth_header(idempotency_key),
                json=payload
            )
        body = response.json()
    except httpx.HTTPError:
        return {
            "success": False,
            "error": {
                "code": "NETWORK_ERROR",
                "message": "결제 서버와 통신하지 못했습니다. 결제가 처리됐을 수 있으니 주문 내역을 확인하세요."
            }
        }
    except ValueError:
        body = None

    # JSON이 아니거나 객체가 아닌 응답은 상태 코드와 관계없이 실패로 봅니다
    if not isinstance(body, dict):
        return {
            "success": False,
            "error": {"code": "INVALID_RESPONSE", "message": "결제 서버의 응답을 읽지 못했습니다."}
        }

    if response.status_code == 200:
        return {"success": True, "data": body}
    return {"success": False, "error": body}

async def confirm_payment(payment_key: str, order_id: str, amount: int) -> dict:
    """
    결제 승인
    https://docs.tosspayments.com/reference#%EA%B2%B0%EC%A0%9C-%EC%8A%B9%EC%9D%B8
    """
    return await request_toss(
        "POST",
        "/payments/confirm",
        idempotency_key=payment_key,
        payload={
            "paymentKey": payment_key,
            "orderId": order_id,
            "amount": amount
        }
    )

async def cancel_payment(payment_key: str, cancel_reason: str) -> dict:
    """
    결제 취소 (전액 취소)
    https://docs.tosspayments.com/reference#%EA%B2%B0%EC%A0%9C-%EC%B7%A8%EC%86%8C
    """
    return await request_toss(
        "POST",
        f"/payments/{quote(payment_key, safe='')}/cancel",
        idempotency_key=f"cancel-{payment_key}",
        payload={"cancelReason": cancel_reason}
    )

async def get_payment(payment_key: str) -> dict:
    """결제 조회"""
    return await request_toss("GET", f"/payments/{quote(payment_key, safe='')}")

async def partial_cancel_payment(
    payment_key: str,
    cancel_reason: str,
    cancel_amount: int
) -> dict:
    """부분 취소"""
    return await request_toss(
        "POST",
        f"/payments/{quote(payment_key, safe='')}/cancel",
        payload={
            "cancelReason": cancel_reason,
            "cancelAmount": cancel_amount
        }
    )
