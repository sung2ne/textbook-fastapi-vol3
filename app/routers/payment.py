import re
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Request, HTTPException
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from app.database import get_session
from app.dependencies import get_templates, get_current_user
from app.crud import order as order_crud
from app.models import User, OrderStatus, PaymentStatus
from app.services.order_validation import validate_order_access, OrderAccessError
from app.services.toss import confirm_payment, PAYMENT_METHOD_MAP
from app.services.payment_validation import validate_payment, PaymentValidationError
from app.services.order_notification import order_notification
from app.models.recommendation import ActionType
from app.services.recommendation.collector import behavior_collector
from app.services.recommendation.realtime import realtime_updater
from app.config import settings

router = APIRouter(prefix="/payment", tags=["payment"])

# 주소로 들어온 값은 누구나 바꿀 수 있으므로, 화면에 쓸 때는 영문·숫자·-·_ 형식일 때만 씁니다
SAFE_TEXT = re.compile(r"[0-9A-Za-z_-]{1,64}")

@router.get("/success")
async def payment_success(
    request: Request,
    paymentKey: str,
    orderId: str,
    amount: int,
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    user: User = Depends(get_current_user)
):
    """결제 성공 (리다이렉트)"""
    # 주문 조회
    order = order_crud.get_order_by_number(session, orderId)
    if not order:
        return templates.TemplateResponse(
            request,
            "payment/fail.html",
            {"message": "주문을 찾을 수 없습니다"}
        )

    # 같은 결제로 이미 승인한 주문 (성공 주소를 새로고침한 경우)
    # 다른 사람의 주문이 드러나지 않도록 주문자 본인일 때만 확인합니다
    if (order.user_id == user.id and order.payment
            and order.payment.payment_key == paymentKey):
        if order.status == OrderStatus.PAID:
            return templates.TemplateResponse(
                request,
                "payment/success.html",
                {"order": order}
            )
        # 입금 대기 등 아직 결제 완료가 아닌 주문은 주문 상세에서 상태를 보여 줍니다
        return RedirectResponse(url=f"/orders/{order.order_number}", status_code=303)

    # 검증 로직을 validate_payment()에 위임
    try:
        validate_payment(order, amount, user.id)
    except PaymentValidationError as e:
        return templates.TemplateResponse(
            request,
            "payment/fail.html",
            {"message": str(e), "order_id": order.order_number}
        )

    # 결제 승인
    result = await confirm_payment(paymentKey, orderId, amount)

    if not result["success"]:
        error = result["error"]
        return templates.TemplateResponse(
            request,
            "payment/fail.html",
            {
                "message": error.get("message", "결제 승인에 실패했습니다"),
                "code": error.get("code"),
                "order_id": order.order_number
            }
        )

    # 결제 정보 업데이트
    payment_data = result["data"]
    payment = order.payment
    payment.payment_key = paymentKey
    payment.method = PAYMENT_METHOD_MAP.get(payment_data.get("method"))
    payment.receipt_url = (payment_data.get("receipt") or {}).get("url")

    # 가상계좌는 승인 응답이 와도 아직 입금 전입니다. status가 DONE일 때만 결제 완료로 바꿉니다
    if payment_data.get("status") != "DONE":
        session.add(payment)
        session.commit()
        return RedirectResponse(url=f"/orders/{order.order_number}", status_code=303)

    payment.status = PaymentStatus.COMPLETED
    payment.completed_at = datetime.now()
    session.add(payment)

    # 주문 상태 업데이트
    order_crud.update_order_status(session, order, OrderStatus.PAID)
    await order_notification.on_status_changed(session, order)
    for item in order.items:
        behavior_collector.track(
            order.user_id, item.product_id, ActionType.PURCHASE,
            value=item.quantity, dedup=False
        )
    await realtime_updater.on_purchase(
        order.user_id, [item.product_id for item in order.items]
    )

    return templates.TemplateResponse(
        request,
        "payment/success.html",
        {"order": order}
    )

@router.get("/fail")
async def payment_fail(
    request: Request,
    code: str = None,
    orderId: str = None,
    templates = Depends(get_templates)
):
    """결제 실패 (리다이렉트)"""
    # 주소의 message는 화면에 쓰지 않습니다. 고정한 문구를 보이고 code만 형식을 확인해 보입니다
    return templates.TemplateResponse(
        request,
        "payment/fail.html",
        {
            "code": code if code and SAFE_TEXT.fullmatch(code) else None,
            "message": "결제가 완료되지 않았습니다. 결제수단을 확인하고 다시 시도해 주세요.",
            "order_id": orderId if orderId and SAFE_TEXT.fullmatch(orderId) else None
        }
    )

# 가변 경로는 success·fail보다 뒤에 있어야 합니다

@router.get("/{order_number}")
async def payment_page(
    request: Request,
    order_number: str,
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    user: User = Depends(get_current_user)
):
    """결제 페이지"""
    order = order_crud.get_order_by_number(session, order_number)
    if not order:
        raise HTTPException(status_code=404, detail="주문을 찾을 수 없습니다")

    try:
        validate_order_access(session, order, user)
    except OrderAccessError:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다")

    # 이미 결제된 주문
    if order.status != OrderStatus.PENDING:
        return RedirectResponse(url=f"/orders/{order_number}", status_code=303)

    # 결제창에 보일 주문 이름
    first_name = order.items[0].product_name
    if len(order.items) == 1:
        order_name = first_name
    else:
        order_name = f"{first_name} 외 {len(order.items) - 1}건"

    return templates.TemplateResponse(
        request,
        "payment/checkout.html",
        {
            "order": order,
            "order_name": order_name,
            "client_key": settings.TOSS_CLIENT_KEY,
            "customer_key": str(uuid.uuid4()),
            "success_url": f"{settings.BASE_URL}/payment/success",
            "fail_url": f"{settings.BASE_URL}/payment/fail"
        }
    )
