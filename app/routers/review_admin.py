import logging
from datetime import datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from app.database import get_session
from app.models import Review, ReviewAnalysis, User, UserRole
from app.routers.notification import get_api_user
from app.services.ai.http_errors import ai_error_to_http
from app.services.review_analysis.summarizer import RepresentativeReviewSelector
from app.services.review_analysis.summary_service import product_summary_service

logger = logging.getLogger(__name__)


async def get_api_admin(user: User = Depends(get_api_user)) -> User:
    """관리자 JSON API용 의존성: 비로그인 401, 관리자가 아니면 403"""
    if user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="권한이 없습니다")

    return user


router = APIRouter(
    prefix="/admin/reviews",
    tags=["review-admin"],
    dependencies=[Depends(get_api_admin)]
)


class FlagRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=200)


async def rebuild_ai_parts(product_id: int):
    """표시·해제 뒤 AI가 만든 글(요약, 대표 리뷰)을 다시 만듭니다. 실패해도 응답에는 영향이 없습니다."""
    try:
        await product_summary_service.refresh_summary(product_id, force=True)
        await RepresentativeReviewSelector().refresh(product_id, force=True)
    except Exception as e:
        logger.error("요약·대표 리뷰 다시 만들기 실패(product_id=%s): %s", product_id, type(e).__name__)


@router.get("/suspicious")
async def get_suspicious_reviews(
    product_id: int | None = None,
    min_score: float = Query(default=0.5, ge=0, le=1),
    session: Session = Depends(get_session)
):
    """의심 리뷰 조회 (관리자). 이미 표시한 리뷰는 뺍니다."""
    query = (
        select(ReviewAnalysis, Review)
        .join(Review, Review.id == ReviewAnalysis.review_id)
        .where(ReviewAnalysis.fake_score >= min_score, Review.is_flagged == False)
    )

    if product_id:
        query = query.where(Review.product_id == product_id)

    rows = session.exec(
        query.order_by(ReviewAnalysis.fake_score.desc(), Review.id).limit(50)
    ).all()

    return {
        "suspicious_reviews": [
            {
                "review_id": a.review_id,
                "product_id": r.product_id,
                "content": r.content[:100],
                "fake_score": a.fake_score,
                "reasons": a.fake_reasons
            }
            for a, r in rows
        ]
    }


@router.post("/{review_id}/flag")
async def flag_review(
    review_id: int,
    body: FlagRequest,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session)
):
    """리뷰 표시 (관리자)"""
    review = session.get(Review, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="리뷰를 찾을 수 없습니다")

    review.is_flagged = True
    review.flag_reason = body.reason.strip()
    review.flagged_at = datetime.now()
    session.add(review)
    session.commit()
    product_id = review.product_id

    await product_summary_service.update_stats(product_id)
    await RepresentativeReviewSelector().invalidate(product_id)
    background_tasks.add_task(rebuild_ai_parts, product_id)

    return {"status": "flagged"}


@router.post("/{review_id}/unflag")
async def unflag_review(
    review_id: int,
    background_tasks: BackgroundTasks,
    session: Session = Depends(get_session)
):
    """표시 해제 (관리자). 사람이 확인해 오탐이라고 판단한 경우"""
    review = session.get(Review, review_id)
    if not review:
        raise HTTPException(status_code=404, detail="리뷰를 찾을 수 없습니다")

    review.is_flagged = False
    review.flag_reason = None
    review.flagged_at = None
    session.add(review)
    session.commit()
    product_id = review.product_id

    await product_summary_service.update_stats(product_id)
    await RepresentativeReviewSelector().invalidate(product_id)
    background_tasks.add_task(rebuild_ai_parts, product_id)

    return {"status": "unflagged"}


@router.post("/products/{product_id}/summary")
async def regenerate_summary(product_id: int):
    """상품 리뷰 요약을 지금 다시 만듭니다 (관리자). 하루에 한 번이라는 간격을 무시합니다."""
    try:
        await product_summary_service.update_stats(product_id)
        created = await product_summary_service.refresh_summary(product_id, force=True)
    except Exception as e:
        raise ai_error_to_http(e) from None

    return {"status": "regenerated" if created else "no_reviews"}
