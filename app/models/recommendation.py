from datetime import datetime
from enum import Enum

from sqlalchemy import Column, JSON
from sqlmodel import SQLModel, Field


class ActionType(str, Enum):
    """사용자 행동 유형"""
    VIEW = "view"              # 상품 조회 (가중치: 1)
    CART = "cart"              # 장바구니 추가 (가중치: 3)
    WISHLIST = "wishlist"      # 위시리스트 (가중치: 2)
    PURCHASE = "purchase"      # 구매 (가중치: 5)
    REVIEW = "review"          # 리뷰 작성 (가중치: 4)
    FEEDBACK = "feedback"      # 추천 카드의 좋아요·관심없음 (Ch 06, 행렬에는 넣지 않음)


class UserBehavior(SQLModel, table=True):
    """사용자 행동 로그"""
    __tablename__ = "user_behaviors"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    product_id: int = Field(foreign_key="products.id", index=True)
    action: ActionType
    value: float | None = None  # 평점, 수량 등
    extra: dict | None = Field(default=None, sa_column=Column(JSON))
    created_at: datetime = Field(default_factory=datetime.now, index=True)


class ProductEmbedding(SQLModel, table=True):
    """상품 임베딩 벡터 (Ch 03에서 사용)"""
    __tablename__ = "product_embeddings"

    id: int | None = Field(default=None, primary_key=True)
    product_id: int = Field(foreign_key="products.id", unique=True)
    embedding: bytes  # float32 배열을 바이트로 저장
    updated_at: datetime = Field(default_factory=datetime.now)


# 행동별 가중치 (여기에 없는 행동은 행렬에 넣지 않습니다)
ACTION_WEIGHTS = {
    ActionType.VIEW: 1.0,
    ActionType.WISHLIST: 2.0,
    ActionType.CART: 3.0,
    ActionType.REVIEW: 4.0,
    ActionType.PURCHASE: 5.0,
}
