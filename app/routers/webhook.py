import base64
import hashlib
import hmac
import json
import logging

from fastapi import APIRouter, Request, HTTPException

from app.config import settings
from app.services.toss import get_payment

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/webhook", tags=["webhook"])

def verify_signature(raw: bytes, signature_header: str, transmission_time: str) -> bool:
    """tosspayments-webhook-signature 헤더 검증"""
    key = settings.TOSS_WEBHOOK_SECURITY_KEY.encode()
    # 서명 대상은 "본문:전송 시각"입니다
    expected = hmac.new(key, raw + b":" + transmission_time.encode(), hashlib.sha256).digest()

    # 헤더에는 "v1:서명"이 쉼표로 이어져 여러 개 들어올 수 있습니다
    for part in signature_header.split(","):
        part = part.strip()
        if not part.startswith("v1:"):
            continue
        try:
            given = base64.b64decode(part[3:])
        except ValueError:
            continue
        if hmac.compare_digest(given, expected):
            return True
    return False

@router.post("/toss")
async def toss_webhook(request: Request):
    """토스페이먼츠 웹훅"""
    raw = await request.body()

    # 보안 키가 있으면 서명을 반드시 검증합니다
    if settings.TOSS_WEBHOOK_SECURITY_KEY:
        signature = request.headers.get("tosspayments-webhook-signature", "")
        sent_at = request.headers.get("tosspayments-webhook-transmission-time", "")
        if not verify_signature(raw, signature, sent_at):
            raise HTTPException(status_code=401, detail="서명이 올바르지 않습니다")

    try:
        data = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="JSON이 아닙니다")
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="JSON 객체가 아닙니다")

    if data.get("eventType") == "PAYMENT_STATUS_CHANGED":
        payload = data.get("data")
        payment_key = payload.get("paymentKey") if isinstance(payload, dict) else None

        if isinstance(payment_key, str) and payment_key:
            # 본문의 status는 믿지 않습니다. 시크릿 키로 결제를 다시 조회한 값만 씁니다
            result = await get_payment(payment_key)
            if result["success"]:
                # 이 책은 상태를 DB에 반영하는 코드까지 만들지 않으므로 재조회한 상태를 기록만 합니다
                logger.info("웹훅 재조회: %s %s", payment_key, result["data"].get("status"))
            else:
                logger.warning("웹훅 재조회 실패: %s", payment_key)

    return {"success": True}
