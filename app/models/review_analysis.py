from datetime import datetime
from enum import Enum

from sqlalchemy import Column, JSON
from sqlmodel import SQLModel, Field


class SentimentType(str, Enum):
    POSITIVE = "positive"
    NEGATIVE = "negative"
    NEUTRAL = "neutral"


class ReviewAnalysis(SQLModel, table=True):
    """리뷰 분석 결과"""
    __tablename__ = "review_analyses"

    id: int | None = Field(default=None, primary_key=True)
    review_id: int = Field(foreign_key="reviews.id", unique=True)

    # 감정 분석
    sentiment: SentimentType
    sentiment_score: float  # -1.0 ~ 1.0

    # 키워드: [{"word": "배송", "sentiment": "positive"}, ...]
    keywords: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))

    # 가짜 리뷰 점수
    fake_score: float = 0.0  # 0.0 ~ 1.0 (높을수록 가짜 의심)
    fake_reasons: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))

    # 메타데이터
    analyzed_at: datetime = Field(default_factory=datetime.now)
    model_version: str = "v1"


class ProductReviewSummary(SQLModel, table=True):
    """상품 리뷰 요약"""
    __tablename__ = "product_review_summaries"

    id: int | None = Field(default=None, primary_key=True)
    product_id: int = Field(foreign_key="products.id", unique=True)

    # 요약 (AI 생성). 아직 만들지 않았으면 빈 문자열
    summary: str = ""
    pros: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    cons: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    summary_generated_at: datetime | None = None

    # 통계 (리뷰가 분석될 때마다 다시 계산)
    total_reviews: int = 0
    positive_count: int = 0
    negative_count: int = 0
    average_rating: float = 0.0

    # 주요 키워드: [{"word": "배송", "count": 12}, ...]
    top_keywords: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))

    updated_at: datetime = Field(default_factory=datetime.now)
