from datetime import datetime, timedelta

from sqlalchemy import desc
from sqlmodel import Session, select, func

from app.models import Product
from app.models.recommendation import UserBehavior, ActionType


class ColdStartHandler:
    """콜드 스타트 처리"""

    def get_popular_products(
        self,
        session: Session,
        limit: int = 10
    ) -> list[int]:
        """최근 30일 구매가 많은 상품 번호 (신규 사용자·비로그인용)"""
        result = session.exec(
            select(
                UserBehavior.product_id,
                func.count(UserBehavior.id).label("purchase_count")
            )
            .join(Product, Product.id == UserBehavior.product_id)
            .where(
                UserBehavior.action == ActionType.PURCHASE,
                UserBehavior.created_at >= datetime.now() - timedelta(days=30),
                Product.is_active == True,
                Product.stock > 0
            )
            .group_by(UserBehavior.product_id)
            .order_by(desc("purchase_count"), UserBehavior.product_id)
            .limit(limit)
        ).all()

        return [r[0] for r in result]

    def get_category_popular(
        self,
        session: Session,
        category_id: int,
        limit: int = 5
    ) -> list[int]:
        """카테고리별 인기 상품 번호"""
        result = session.exec(
            select(Product.id)
            .join(UserBehavior, UserBehavior.product_id == Product.id)
            .where(
                Product.category_id == category_id,
                Product.is_active == True,
                Product.stock > 0,
                UserBehavior.action == ActionType.PURCHASE
            )
            .group_by(Product.id)
            .order_by(desc(func.count(UserBehavior.id)), Product.id)
            .limit(limit)
        ).all()

        return list(result)

    def get_default_products(
        self,
        session: Session,
        limit: int = 10,
        exclude: set[int] | None = None
    ) -> list[int]:
        """구매 기록이 아직 부족할 때 채울 상품: 추천 상품 표시한 것, 최신 순"""
        statement = (
            select(Product.id)
            .where(Product.is_active == True, Product.stock > 0)
            .order_by(Product.is_featured.desc(), Product.created_at.desc(), Product.id)
        )
        if exclude:
            statement = statement.where(Product.id.not_in(exclude))

        return list(session.exec(statement.limit(limit)).all())


cold_start = ColdStartHandler()
