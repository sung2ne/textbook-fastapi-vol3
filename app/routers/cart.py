from fastapi import APIRouter, Depends, Request, HTTPException
from fastapi.responses import JSONResponse
from sqlmodel import Session
import uuid

from app.config import settings
from app.database import get_session
from app.dependencies import get_current_user_optional
from app.crud import cart as cart_crud, product as product_crud
from app.models import Cart, User
from app.models.recommendation import ActionType
from app.services.recommendation.collector import behavior_collector
from app.services.recommendation.realtime import realtime_updater
from app.schemas.cart import AddToCartRequest, UpdateCartItemRequest, MAX_ITEM_QUANTITY
from fastapi import APIRouter, Depends, Request, Form, HTTPException
from fastapi.responses import RedirectResponse
from app.dependencies import get_templates, get_current_cart
from app.crud import cart as cart_crud
from app.models import Cart
from app.schemas.cart import MAX_ITEM_QUANTITY
from app.services.shipping import calculate_shipping_fee, get_free_shipping_remaining

router = APIRouter(prefix="/api/cart", tags=["cart-api"])

def get_cart_identifier(request: Request, user: User | None):
    """장바구니 식별자 반환"""
    if user:
        return {"user_id": user.id}
    else:
        session_id = request.cookies.get("cart_session")
        if not session_id:
            session_id = str(uuid.uuid4())
        return {"session_id": session_id}

def find_cart(request: Request, session: Session, user: User | None) -> Cart | None:
    """호출자의 장바구니 조회 (없으면 None, 새로 만들지 않음)"""
    if user:
        return cart_crud.get_cart(session, user_id=user.id)
    session_id = request.cookies.get("cart_session")
    if session_id:
        return cart_crud.get_cart(session, session_id=session_id)
    return None

@router.post("/add")
async def add_to_cart(
    request: Request,
    data: AddToCartRequest,
    session: Session = Depends(get_session),
    user: User | None = Depends(get_current_user_optional)
):
    """장바구니 담기"""
    # 상품 확인
    product = product_crud.get_product(session, data.product_id)
    if not product or not product.is_active:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")

    # 장바구니 가져오기
    identifier = get_cart_identifier(request, user)
    cart = cart_crud.get_or_create_cart(session, **identifier)

    # 이미 담긴 수량까지 더해서 재고와 최대 수량을 확인
    in_cart = sum(i.quantity for i in cart.items if i.product_id == product.id)
    if in_cart + data.quantity > product.stock:
        raise HTTPException(status_code=400, detail="재고가 부족합니다")
    if in_cart + data.quantity > MAX_ITEM_QUANTITY:
        raise HTTPException(
            status_code=400,
            detail=f"한 상품은 최대 {MAX_ITEM_QUANTITY}개까지 담을 수 있습니다"
        )

    # 상품 추가
    item = cart_crud.add_to_cart(session, cart, data.product_id, data.quantity)
    if user:
        behavior_collector.track(user.id, product.id, ActionType.CART, value=data.quantity)
        await realtime_updater.on_user_action(user.id, product.id, "cart")

    # 응답
    response = JSONResponse({
        "success": True,
        "message": "장바구니에 담았습니다",
        "cart_quantity": cart.total_quantity
    })

    # 비회원인 경우 세션 쿠키 설정
    if not user and "session_id" in identifier:
        response.set_cookie(
            key="cart_session",
            value=identifier["session_id"],
            max_age=60 * 60 * 24 * 30,  # 30일
            httponly=True,
            samesite="lax",
            secure=not settings.DEBUG
        )

    return response

@router.put("/items/{item_id}")
async def update_cart_item(
    item_id: int,
    data: UpdateCartItemRequest,
    request: Request,
    session: Session = Depends(get_session),
    user: User | None = Depends(get_current_user_optional)
):
    """수량 변경"""
    # 내 장바구니에 담긴 항목만 바꿀 수 있습니다. 남의 항목이면 있는지도 알려 주지 않고 404
    cart = find_cart(request, session, user)
    item = cart_crud.get_cart_item(session, cart, item_id) if cart else None
    if not item:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")

    if data.quantity > item.product.stock:
        raise HTTPException(status_code=400, detail="재고가 부족합니다")

    item = cart_crud.update_cart_item(session, item, data.quantity)

    if item is None:
        return {"success": True, "message": "상품이 삭제되었습니다"}

    return {
        "success": True,
        "quantity": item.quantity,
        "subtotal": item.subtotal
    }

@router.delete("/items/{item_id}")
async def remove_cart_item(
    item_id: int,
    request: Request,
    session: Session = Depends(get_session),
    user: User | None = Depends(get_current_user_optional)
):
    """상품 삭제"""
    cart = find_cart(request, session, user)
    item = cart_crud.get_cart_item(session, cart, item_id) if cart else None
    if not item:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")

    cart_crud.remove_from_cart(session, item)
    return {"success": True, "message": "삭제되었습니다"}

# 페이지 라우터
page_router = APIRouter(tags=["cart-page"])

@page_router.get("/cart")
async def cart_page(
    request: Request,
    templates = Depends(get_templates),
    cart: Cart | None = Depends(get_current_cart)
):
    """장바구니 페이지"""
    total_price = cart.total_price if cart else 0

    return templates.TemplateResponse(
        request,
        "cart/index.html",
        {
            "cart": cart,
            "max_quantity": MAX_ITEM_QUANTITY,
            "shipping_fee": calculate_shipping_fee(total_price),
            "free_shipping_remaining": get_free_shipping_remaining(total_price)
        }
    )

@page_router.post("/cart/update/{item_id}")
async def update_item_form(
    item_id: int,
    quantity: int = Form(..., ge=0, le=MAX_ITEM_QUANTITY),
    session: Session = Depends(get_session),
    cart: Cart | None = Depends(get_current_cart)
):
    """수량 변경 (폼)"""
    # 내 장바구니에 담긴 항목만 바꿀 수 있습니다
    item = cart_crud.get_cart_item(session, cart, item_id) if cart else None
    if not item:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")

    if quantity > item.product.stock:
        raise HTTPException(status_code=400, detail="재고가 부족합니다")

    cart_crud.update_cart_item(session, item, quantity)
    return RedirectResponse(url="/cart", status_code=303)

@page_router.post("/cart/remove/{item_id}")
async def remove_item_form(
    item_id: int,
    session: Session = Depends(get_session),
    cart: Cart | None = Depends(get_current_cart)
):
    """상품 삭제 (폼)"""
    item = cart_crud.get_cart_item(session, cart, item_id) if cart else None
    if not item:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")

    cart_crud.remove_from_cart(session, item)
    return RedirectResponse(url="/cart", status_code=303)

@page_router.post("/cart/clear")
async def clear_cart_form(
    session: Session = Depends(get_session),
    cart: Cart | None = Depends(get_current_cart)
):
    """장바구니 비우기"""
    if cart:
        cart_crud.clear_cart(session, cart)
    return RedirectResponse(url="/cart", status_code=303)
