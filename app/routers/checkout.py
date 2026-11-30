from fastapi import APIRouter, Depends, Request, Form, HTTPException
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from app.database import get_session
from app.dependencies import get_templates, get_current_user, get_current_cart
from app.crud import cart as cart_crud, user as user_crud
from app.models import User, Cart
from app.services.cart_validation import validate_cart, CartValidationError
from app.services.shipping import calculate_shipping_fee
from fastapi import Depends, Request, Form
from sqlmodel import Session, update
from app.crud import order as order_crud
from app.models import User, Cart, Product, Address, AddressCreate
from app.services.order_number import generate_order_number
from app.services.order_notification import order_notification

router = APIRouter(tags=["checkout"])

@router.get("/checkout")
async def checkout_page(
    request: Request,
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    user: User = Depends(get_current_user),
    cart: Cart | None = Depends(get_current_cart)
):
    """주문서 작성 페이지"""
    # 장바구니 확인
    if not cart or not cart.items:
        return RedirectResponse(url="/cart", status_code=303)

    # 장바구니 검증
    try:
        validate_cart(session, cart)
    except CartValidationError as e:
        return templates.TemplateResponse(
            request,
            "checkout/error.html",
            {"errors": e.errors}
        )

    # 배송지 목록
    addresses = user_crud.get_user_addresses(session, user.id)
    default_address = next((a for a in addresses if a.is_default), None)

    # 배송비 계산
    shipping_fee = calculate_shipping_fee(cart.total_price)
    final_price = cart.total_price + shipping_fee

    return templates.TemplateResponse(
        request,
        "checkout/index.html",
        {
            "cart": cart,
            "addresses": addresses,
            "default_address": default_address,
            "shipping_fee": shipping_fee,
            "final_price": final_price
        }
    )

@router.post("/checkout")
async def create_order(
    request: Request,
    recipient: str = Form(..., max_length=100),
    phone: str = Form(..., max_length=20),
    zipcode: str = Form(..., max_length=10),
    address1: str = Form(..., max_length=200),
    address2: str = Form(None, max_length=200),
    memo: str = Form(None),
    save_address: bool = Form(False),
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    user: User = Depends(get_current_user),
    cart: Cart | None = Depends(get_current_cart)
):
    """주문 생성"""
    # 장바구니 확인
    if not cart or not cart.items:
        return RedirectResponse(url="/cart", status_code=303)

    # 장바구니 검증
    try:
        validate_cart(session, cart)
    except CartValidationError as e:
        return templates.TemplateResponse(
            request,
            "checkout/error.html",
            {"errors": e.errors}
        )

    # 배송비 계산
    shipping_fee = calculate_shipping_fee(cart.total_price)

    # 주문 생성 (flush만 하고 커밋은 맨 끝에서 한 번)
    order_number = generate_order_number()
    order = order_crud.create_order(
        session=session,
        user_id=user.id,
        order_number=order_number,
        total_price=cart.total_price,
        shipping_fee=shipping_fee,
        recipient=recipient,
        phone=phone,
        zipcode=zipcode,
        address1=address1,
        address2=address2,
        memo=memo,
        cart_items=cart.items
    )

    # 재고 차감: 재고가 충분할 때만 줄이는 조건부 UPDATE
    for item in cart.items:
        product_name = item.product.name
        result = session.exec(
            update(Product)
            .where(Product.id == item.product_id, Product.stock >= item.quantity)
            .values(stock=Product.stock - item.quantity)
        )
        if result.rowcount != 1:
            # 그 사이 다른 주문이 재고를 가져갔다면 지금까지의 변경을 모두 되돌림
            session.rollback()
            return templates.TemplateResponse(
                request,
                "checkout/error.html",
                {"errors": [f"'{product_name}' 재고가 부족합니다."]}
            )

    # 장바구니 비우기 (clear_cart()는 안에서 커밋하므로 여기서는 쓰지 않음)
    for item in list(cart.items):
        session.delete(item)

    # 배송지 저장
    if save_address:
        address_create = AddressCreate(
            name="새 배송지",
            recipient=recipient,
            phone=phone,
            zipcode=zipcode,
            address1=address1,
            address2=address2,
            is_default=False
        )
        session.add(Address(user_id=user.id, **address_create.model_dump()))

    # 커밋은 한 번만
    session.commit()
    session.refresh(order)

    # 주문 접수 알림
    await order_notification.on_order_placed(session, order)

    # 결제 페이지로 이동
    return RedirectResponse(
        url=f"/payment/{order.order_number}",
        status_code=303
    )
