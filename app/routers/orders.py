from fastapi import APIRouter, Depends, Request, HTTPException, Query
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from app.database import get_session
from app.dependencies import get_templates, get_current_user
from app.crud import order as order_crud
from app.models import User, OrderStatus, PaymentStatus
from app.services.order_validation import validate_order_access, validate_order_cancellable, OrderAccessError
from app.services.toss import cancel_payment
from app.services.order_notification import order_notification

router = APIRouter(prefix="/orders", tags=["orders"])

@router.get("")
async def order_list(
    request: Request,
    page: int = Query(1, ge=1),
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    user: User = Depends(get_current_user)
):
    """주문 내역 목록"""
    per_page = 10
    skip = (page - 1) * per_page

    # 한 건 더 읽어서 다음 쪽이 있는지 확인
    orders = order_crud.get_user_orders(session, user.id, skip=skip, limit=per_page + 1)
    has_next = len(orders) > per_page

    return templates.TemplateResponse(
        request,
        "orders/list.html",
        {
            "orders": orders[:per_page],
            "page": page,
            "has_next": has_next
        }
    )

@router.get("/{order_number}")
async def order_detail(
    request: Request,
    order_number: str,
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    user: User = Depends(get_current_user)
):
    """주문 상세"""
    order = order_crud.get_order_by_number(session, order_number)
    if not order:
        raise HTTPException(status_code=404, detail="주문을 찾을 수 없습니다")

    try:
        validate_order_access(session, order, user)
    except OrderAccessError:
        raise HTTPException(status_code=403, detail="접근 권한이 없습니다")

    return templates.TemplateResponse(
        request,
        "orders/detail.html",
        {"order": order}
    )

@router.post("/{order_number}/cancel")
async def cancel_order(
    order_number: str,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user)
):
    """주문 취소"""
    order = order_crud.get_order_by_number(session, order_number)
    if not order:
        raise HTTPException(status_code=404, detail="주문을 찾을 수 없습니다")

    try:
        validate_order_access(session, order, user)
        validate_order_cancellable(order)
    except OrderAccessError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # 결제가 완료된 주문은 PG사 결제도 취소 (결제 대기 중인 주문은 취소할 결제가 없습니다)
    if (order.payment and order.payment.payment_key
            and order.payment.status == PaymentStatus.COMPLETED):
        result = await cancel_payment(
            order.payment.payment_key,
            "고객 요청에 의한 취소"
        )

        if not result["success"]:
            error = result["error"]
            raise HTTPException(
                status_code=400,
                detail=f"결제 취소 실패: {error.get('message')}"
            )

        # 결제 상태 업데이트 (아래 cancel_order가 주문 상태와 함께 커밋합니다)
        order.payment.status = PaymentStatus.CANCELLED
        session.add(order.payment)

    order_crud.cancel_order(session, order)
    await order_notification.on_status_changed(session, order)

    return RedirectResponse(url=f"/orders/{order_number}", status_code=303)
