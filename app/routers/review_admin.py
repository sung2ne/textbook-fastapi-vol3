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
from collections import Counter
from datetime import timedelta
from typing import Literal
from fastapi import Request
from app.dependencies import get_current_admin_user, get_templates
from app.models import Product, ProductReviewSummary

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


@router.get("/overview")
async def get_overview(
    product_id: int | None = None,
    days: int = Query(default=30, ge=1, le=90),
    session: Session = Depends(get_session)
):
    """리뷰 분석 개요. 분석된 리뷰가 없어도 같은 모양의 0 값을 돌려줍니다."""
    cutoff = datetime.now() - timedelta(days=days)

    # 기본 쿼리
    base_query = (
        select(ReviewAnalysis)
        .join(Review, Review.id == ReviewAnalysis.review_id)
        .where(Review.created_at >= cutoff, Review.is_flagged == False)
    )

    if product_id:
        base_query = base_query.where(Review.product_id == product_id)

    analyses = session.exec(base_query).all()

    if not analyses:
        # 화면이 NaN%나 undefined를 그리지 않도록 같은 키를 0으로 채워 돌려줍니다
        return {
            "total_reviews": 0,
            "sentiment_distribution": {"positive": 0, "negative": 0, "neutral": 0},
            "average_sentiment_score": 0,
            "positive_ratio": 0,
            "suspicious_reviews": 0,
            "suspicious_ratio": 0,
            "period_days": days
        }

    # 감정 분포
    sentiment_dist = {
        "positive": 0,
        "negative": 0,
        "neutral": 0
    }

    for a in analyses:
        sentiment_dist[a.sentiment.value] += 1

    # 평균 점수
    avg_score = sum(a.sentiment_score for a in analyses) / len(analyses)

    # 가짜 리뷰 통계
    suspicious_count = sum(1 for a in analyses if a.fake_score >= 0.5)

    return {
        "total_reviews": len(analyses),
        "sentiment_distribution": sentiment_dist,
        "average_sentiment_score": round(avg_score, 2),
        "positive_ratio": round(sentiment_dist["positive"] / len(analyses), 2),
        "suspicious_reviews": suspicious_count,
        "suspicious_ratio": round(suspicious_count / len(analyses), 2),
        "period_days": days
    }


@router.get("/trends")
async def get_sentiment_trends(
    product_id: int | None = None,
    days: int = Query(default=30, ge=1, le=90),
    session: Session = Depends(get_session)
):
    """감정 트렌드"""
    cutoff = datetime.now() - timedelta(days=days)

    query = select(Review, ReviewAnalysis).join(
        ReviewAnalysis,
        Review.id == ReviewAnalysis.review_id
    ).where(Review.created_at >= cutoff, Review.is_flagged == False)

    if product_id:
        query = query.where(Review.product_id == product_id)

    results = session.exec(query).all()

    # 일별 집계
    daily_data = {}

    for review, analysis in results:
        date_key = review.created_at.strftime("%Y-%m-%d")

        if date_key not in daily_data:
            daily_data[date_key] = {
                "date": date_key,
                "count": 0,
                "positive": 0,
                "negative": 0,
                "neutral": 0,
                "avg_score": 0,
                "scores": []
            }

        daily_data[date_key]["count"] += 1
        daily_data[date_key][analysis.sentiment.value] += 1
        daily_data[date_key]["scores"].append(analysis.sentiment_score)

    # 평균 계산
    for data in daily_data.values():
        if data["scores"]:
            data["avg_score"] = round(
                sum(data["scores"]) / len(data["scores"]), 2
            )
        del data["scores"]

    # 날짜순 정렬
    trends = sorted(daily_data.values(), key=lambda x: x["date"])

    return {"trends": trends}


@router.get("/keywords/top")
async def get_top_keywords(
    product_id: int | None = None,
    limit: int = Query(default=20, ge=1, le=50),
    session: Session = Depends(get_session)
):
    """상위 키워드"""
    query = (
        select(ReviewAnalysis)
        .join(Review, Review.id == ReviewAnalysis.review_id)
        .where(Review.is_flagged == False)
    )

    if product_id:
        query = query.where(Review.product_id == product_id)

    analyses = session.exec(query).all()

    # 키워드 집계 (저장된 키워드는 {"word": …, "sentiment": …} 모양입니다)
    keyword_counter = Counter()

    for a in analyses:
        for kw in a.keywords:
            keyword_counter[kw["word"]] += 1

    top_keywords = [
        {"keyword": word, "count": count}
        for word, count in keyword_counter.most_common(limit)
    ]

    return {"keywords": top_keywords}


@router.get("/products/ranking")
async def get_product_ranking(
    sort_by: Literal["positive_ratio", "review_count", "avg_rating"] = "positive_ratio",
    limit: int = Query(default=10, ge=1, le=50),
    session: Session = Depends(get_session)
):
    """상품별 리뷰 랭킹. 정렬 기준의 이름 그대로 정렬합니다."""
    rows = session.exec(
        select(ProductReviewSummary, Product.name)
        .join(Product, Product.id == ProductReviewSummary.product_id)
        .where(ProductReviewSummary.total_reviews > 0)
    ).all()

    sort_keys = {
        # 긍정 개수가 아니라 긍정 비율. 비율이 같으면 리뷰가 많은 쪽이 앞
        "positive_ratio": lambda s: (s.positive_count / s.total_reviews, s.total_reviews),
        "review_count": lambda s: s.total_reviews,
        "avg_rating": lambda s: s.average_rating,
    }
    rows.sort(key=lambda row: sort_keys[sort_by](row[0]), reverse=True)

    return {
        "ranking": [
            {
                "product_id": s.product_id,
                "product_name": name,
                "total_reviews": s.total_reviews,
                "positive_count": s.positive_count,
                "negative_count": s.negative_count,
                "average_rating": s.average_rating,
                "positive_ratio": round(s.positive_count / s.total_reviews, 2)
            }
            for s, name in rows[:limit]
        ]
    }


page_router = APIRouter(prefix="/admin/reviews", tags=["review-admin-page"])


@page_router.get("/dashboard")
async def review_dashboard(
    request: Request,
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    admin: User = Depends(get_current_admin_user)
):
    """리뷰 분석 대시보드 화면"""
    products = session.exec(
        select(Product.id, Product.name).order_by(Product.name).limit(300)
    ).all()

    return templates.TemplateResponse(
        request,
        "admin/review_dashboard.html",
        {"products": products}
    )
