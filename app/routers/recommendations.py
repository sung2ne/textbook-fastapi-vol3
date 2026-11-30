import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlmodel import Session

from app.database import get_session
from app.dependencies import (
    get_current_cart, get_current_user, get_current_user_optional, get_templates
)
from app.models import Cart, Product, User
from app.models.recommendation import ActionType
from app.routers.notification import get_api_user
from app.services.ai.guard import enforce_user_quota, limit_input
from app.services.ai.http_errors import ai_error_to_http
from app.services.recommendation.ai_recommender import NaturalLanguageRecommender
from app.services.recommendation.collector import behavior_collector
from app.services.recommendation.service import recommendation_service
from app.services.chatbot.ab_test import ab_test

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/recommendations", tags=["recommendations"])  # HTML 조각과 화면
api_router = APIRouter(prefix="/api/recommendations", tags=["recommendations-api"])  # JSON


def render_cards(request: Request, templates, cards: list[dict]):
    """추천 카드 목록을 HTML 조각으로 만듭니다."""
    return templates.TemplateResponse(
        request, "partials/recommendation_card.html", {"recommendations": cards}
    )


@router.get("/home")
async def home_recommendations(
    request: Request,
    limit: int = Query(default=8, ge=1, le=20),
    session: Session = Depends(get_session),
    user: User | None = Depends(get_current_user_optional),
    templates = Depends(get_templates)
):
    """홈 화면 추천 (HTML 조각, A/B 테스트)"""
    cards = None

    if user:
        variant = ab_test.get_variant("home_recommendation", user.id)
        if variant and variant.config["ai"]:
            try:
                cards = await recommendation_service.get_ai_home_recommendations(
                    session, user.id, 3
                )
            except Exception as e:
                logger.warning("AI 홈 추천 실패, 규칙 추천으로 대신합니다: %s", type(e).__name__)

    if not cards:
        cards = await recommendation_service.get_home_recommendations(
            session=session,
            user_id=user.id if user else None,
            limit=limit
        )

    return render_cards(request, templates, cards)


@router.get("/product/{product_id}/similar")
async def similar_products(
    request: Request,
    product_id: int,
    limit: int = Query(default=5, ge=1, le=10),
    session: Session = Depends(get_session),
    templates = Depends(get_templates)
):
    """유사 상품 추천 (HTML 조각)"""
    cards = await recommendation_service.get_similar_products(
        session=session,
        product_id=product_id,
        limit=limit
    )

    return render_cards(request, templates, cards)


@router.get("/product/{product_id}/bought-together")
async def bought_together(
    request: Request,
    product_id: int,
    limit: int = Query(default=3, ge=1, le=5),
    session: Session = Depends(get_session),
    templates = Depends(get_templates)
):
    """함께 구매한 상품 (HTML 조각)"""
    cards = await recommendation_service.get_frequently_bought_together(
        session=session,
        product_id=product_id,
        limit=limit
    )

    return render_cards(request, templates, cards)


@router.get("/cart")
async def cart_recommendations(
    request: Request,
    cart: Cart | None = Depends(get_current_cart),
    session: Session = Depends(get_session),
    templates = Depends(get_templates)
):
    """장바구니 기반 추천 (HTML 조각). 2권의 get_current_cart가 로그인·비회원 장바구니를 모두 찾아 줍니다."""
    cart_product_ids = [item.product_id for item in cart.items] if cart else []

    cards = []
    if cart_product_ids:
        cards = await recommendation_service.get_cart_recommendations(
            session, cart_product_ids
        )

    return render_cards(request, templates, cards)


@router.get("/ai")
async def ai_recommendation_page(
    request: Request,
    user: User = Depends(get_current_user),
    templates = Depends(get_templates)
):
    """AI 추천받기 화면 (로그인 필요)"""
    return templates.TemplateResponse(request, "ai_recommendation.html", {})


class AIQuery(BaseModel):
    """JSON 본문으로 받습니다. 함수 인자에 `query: str`만 쓰면 쿼리 문자열 매개변수가 됩니다."""
    query: str = Field(min_length=1, max_length=200)


class FeedbackRequest(BaseModel):
    product_id: int
    feedback: Literal["like", "dislike"]


@api_router.post("/ai")
async def ai_recommendation(
    body: AIQuery,
    session: Session = Depends(get_session),
    user: User = Depends(get_api_user)
):
    """AI 추천 (자연어 요청). 로그인 → 입력 길이 → 하루 호출 횟수 순서로 막습니다."""
    try:
        query = limit_input(body.query)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        await enforce_user_quota(user.id)
        return await NaturalLanguageRecommender().recommend_by_query(session, query)
    except Exception as e:
        raise ai_error_to_http(e) from None


@api_router.post("/feedback")
async def recommendation_feedback(
    body: FeedbackRequest,
    session: Session = Depends(get_session),
    user: User = Depends(get_api_user)
):
    """추천 카드의 좋아요·관심없음을 행동 기록으로 남깁니다."""
    product = session.get(Product, body.product_id)
    if not product or not product.is_active:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")

    behavior_collector.track(
        user.id,
        product.id,
        ActionType.FEEDBACK,
        value=1.0 if body.feedback == "like" else -1.0,
        extra={"feedback": body.feedback}
    )

    return {"status": "recorded"}
