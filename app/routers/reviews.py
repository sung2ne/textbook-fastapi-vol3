from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.database import get_session
from app.models import Order, OrderItem, OrderStatus, Product, Review, User
from app.models.recommendation import ActionType
from app.routers.notification import get_api_user
from app.services.ai.guard import AIQuotaExceeded, enforce_user_quota
from app.services.recommendation.collector import behavior_collector
from app.services.review_analysis.service import analyze_in_background
from app.services.review_analysis.keywords import KeywordCloudGenerator, ProductKeywordAggregator
from fastapi import Query
from app.services.review_analysis.summarizer import RepresentativeReviewSelector
from app.services.review_analysis.summary_service import product_summary_service

router = APIRouter(prefix="/api/products/{product_id}", tags=["reviews"])

# 결제가 끝난 주문 상태
PAID_STATUSES = (
    OrderStatus.PAID, OrderStatus.PREPARING,
    OrderStatus.SHIPPING, OrderStatus.DELIVERED
)


class ReviewCreate(BaseModel):
    rating: int = Field(ge=1, le=5)
    # 앞뒤 공백을 먼저 자른 뒤 길이를 검사합니다(공백만 있는 글이 통과하지 않게)
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=2000)]


@router.post("/reviews", status_code=201)
async def create_review(
    product_id: int,
    body: ReviewCreate,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session),
    user: User = Depends(get_api_user)
):
    """리뷰 작성"""
    product = session.get(Product, product_id)
    if not product or not product.is_active:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")

    # 이 상품을 결제한 사용자만
    bought = session.exec(
        select(OrderItem.id)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.user_id == user.id,
            OrderItem.product_id == product_id,
            Order.status.in_(PAID_STATUSES)
        )
        .limit(1)
    ).first()
    if bought is None:
        raise HTTPException(status_code=403, detail="구매한 상품에만 리뷰를 쓸 수 있습니다")

    # 리뷰 저장 (같은 상품에 두 번째 리뷰는 막습니다)
    review = Review(
        product_id=product_id,
        user_id=user.id,
        content=body.content,
        rating=body.rating
    )
    session.add(review)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(status_code=409, detail="이미 이 상품에 리뷰를 썼습니다")
    session.refresh(review)

    # 리뷰 작성도 추천에 쓰는 행동 기록입니다 (PART 08)
    behavior_collector.track(user.id, product_id, ActionType.REVIEW, value=body.rating)

    # 비동기 분석 (응답을 보낸 뒤 백그라운드에서)
    try:
        await enforce_user_quota(user.id)
        background_tasks.add_task(analyze_in_background, review.id)
        analysis = "scheduled"
    except AIQuotaExceeded:
        analysis = "skipped"

    return {"id": review.id, "message": "리뷰가 등록되었습니다.", "analysis": analysis}


def get_active_product(session: Session, product_id: int) -> Product:
    """판매 중인 상품만. 없으면 404"""
    product = session.get(Product, product_id)
    if not product or not product.is_active:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")

    return product


@router.get("/keywords")
async def get_product_keywords(
    product_id: int,
    session: Session = Depends(get_session)
):
    """상품 키워드 조회"""
    get_active_product(session, product_id)

    return await ProductKeywordAggregator().aggregate(session, product_id)


@router.get("/keyword-cloud")
async def get_keyword_cloud(
    product_id: int,
    session: Session = Depends(get_session)
):
    """워드 클라우드 데이터"""
    get_active_product(session, product_id)
    data = await KeywordCloudGenerator().generate(session, product_id)

    return {"data": data}


@router.get("/review-summary")
async def get_review_summary(
    product_id: int,
    session: Session = Depends(get_session)
):
    """리뷰 요약 조회 (저장된 값만. AI 요약은 리뷰 분석 뒤 백그라운드에서 만들어집니다)"""
    get_active_product(session, product_id)
    summary = product_summary_service.get_summary(session, product_id)

    if summary is None:
        return {
            "summary": "", "pros": [], "cons": [],
            "total_reviews": 0, "average_rating": 0.0,
            "positive_count": 0, "negative_count": 0
        }

    return {
        "summary": summary.summary,
        "pros": summary.pros,
        "cons": summary.cons,
        "total_reviews": summary.total_reviews,
        "average_rating": summary.average_rating,
        "positive_count": summary.positive_count,
        "negative_count": summary.negative_count
    }


@router.get("/representative-reviews")
async def get_representative_reviews(
    product_id: int,
    count: int = Query(default=3, ge=1, le=5),
    session: Session = Depends(get_session)
):
    """대표 리뷰 조회 (저장된 값만. 로그인하지 않은 방문자도 읽지만 AI를 부르지 않습니다)"""
    get_active_product(session, product_id)
    reviews = await RepresentativeReviewSelector().get(product_id, count)

    return {"reviews": reviews}
