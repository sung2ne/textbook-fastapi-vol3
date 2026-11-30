from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import UniqueConstraint
from sqlmodel import SQLModel, Field, Relationship

if TYPE_CHECKING:
    from app.models.user import User


class Review(SQLModel, table=True):
    """상품 리뷰"""
    __tablename__ = "reviews"
    # 한 사용자는 한 상품에 리뷰를 한 번만 쓸 수 있습니다
    __table_args__ = (UniqueConstraint("user_id", "product_id", name="uq_review_user_product"),)

    id: int | None = Field(default=None, primary_key=True)
    product_id: int = Field(foreign_key="products.id", index=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    rating: int = Field(ge=1, le=5)
    content: str = Field(max_length=2000)
    helpful_count: int = 0

    # 관리자가 의심 리뷰로 표시한 리뷰는 요약·통계에서 빠집니다
    is_flagged: bool = False
    flag_reason: str | None = Field(default=None, max_length=200)
    flagged_at: datetime | None = None

    created_at: datetime = Field(default_factory=datetime.now, index=True)

    user: "User" = Relationship()
