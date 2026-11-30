from urllib.parse import quote

from fastapi import Request, Depends, HTTPException
from sqlmodel import Session
from app.database import get_session
from app.services.session import get_session as get_user_session
from app.services.cart_session import get_cart_session_id
from app.crud import user as user_crud
from app.crud import cart as cart_crud
from app.models import User, UserRole, Cart
from app.templating import templates
import redis.asyncio as redis
from app.redis import get_redis

async def get_current_user_optional(
    request: Request,
    session: Session = Depends(get_session)
) -> User | None:
    """현재 사용자 (로그인 선택)"""
    user_session = get_user_session(request)
    if not user_session:
        return None

    user_id = user_session.get("user_id")
    if not user_id:
        return None

    user = user_crud.get_user(session, user_id)
    # 비활성화된 회원은 이미 받은 쿠키가 있어도 로그인하지 않은 것으로 취급
    if user is None or not user.is_active:
        return None
    return user

async def get_current_user(
    request: Request,
    user: User | None = Depends(get_current_user_optional)
) -> User:
    """현재 사용자 (로그인 필수) - 비로그인이면 로그인 페이지로 이동"""
    if not user:
        target = request.url.path
        if request.url.query:
            target += f"?{request.url.query}"
        raise HTTPException(
            status_code=303,
            headers={"Location": f"/login?next={quote(target, safe='')}"}
        )
    return user

async def get_current_admin_user(
    user: User = Depends(get_current_user)
) -> User:
    """관리자 사용자"""
    if user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="권한이 없습니다")
    return user

async def get_current_cart(
    request: Request,
    session: Session = Depends(get_session),
    user: User | None = Depends(get_current_user_optional)
) -> Cart | None:
    """현재 장바구니"""
    if user:
        return cart_crud.get_or_create_cart(session, user_id=user.id)

    session_id = get_cart_session_id(request)
    if session_id:
        try:
            return cart_crud.get_or_create_cart(session, session_id=session_id)
        except Exception:
            return None

    return None

async def get_cart_count(
    cart: Cart | None = Depends(get_current_cart)
) -> int:
    """장바구니 상품 수"""
    if not cart:
        return 0
    return cart.total_quantity

class UserTemplates:
    """요청 하나에서 쓰는 템플릿 도우미 - 로그인 사용자 정보를 context에 합쳐 렌더링"""

    def __init__(self, user: User | None, cart_count: int = 0):
        self.user = user
        self.cart_count = cart_count

    def TemplateResponse(self, request: Request, name: str, context: dict | None = None, **kwargs):
        merged = {
            "current_user": self.user,
            "cart_count": self.cart_count,
            **(context or {}),
        }
        return templates.TemplateResponse(
            request,
            name,
            merged,
            **kwargs
        )

async def get_templates(
    user: User | None = Depends(get_current_user_optional),
    cart_count: int = Depends(get_cart_count)
) -> UserTemplates:
    """요청마다 새 UserTemplates를 만들어 돌려줌"""
    return UserTemplates(user, cart_count)


async def get_redis_client() -> redis.Redis:
    """Redis 클라이언트 의존성"""
    return await get_redis()
