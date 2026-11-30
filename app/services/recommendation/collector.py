import logging
from datetime import datetime, timedelta

from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, select

from app.database import engine
from app.models.recommendation import UserBehavior, ActionType

logger = logging.getLogger(__name__)

DEDUP_SECONDS = 60  # 같은 행동이 이 시간 안에 또 오면 기록하지 않습니다


class BehaviorCollector:
    """사용자 행동 수집기"""

    def track(
        self,
        user_id: int,
        product_id: int,
        action: ActionType,
        value: float | None = None,
        extra: dict | None = None,
        dedup: bool = True
    ) -> bool:
        """행동 기록. 기록했으면 True. 실패해도 예외를 올리지 않습니다."""
        # 요청의 세션과 따로, 짧게 열고 닫는 세션을 씁니다.
        # 기록이 실패해도 상품 상세나 장바구니 담기 같은 본 요청이 깨지지 않게 하기 위해서입니다.
        try:
            with Session(engine) as session:
                if dedup:
                    since = datetime.now() - timedelta(seconds=DEDUP_SECONDS)
                    recent = session.exec(
                        select(UserBehavior.id).where(
                            UserBehavior.user_id == user_id,
                            UserBehavior.product_id == product_id,
                            UserBehavior.action == action,
                            UserBehavior.created_at >= since
                        ).limit(1)
                    ).first()
                    if recent is not None:
                        return False

                session.add(UserBehavior(
                    user_id=user_id,
                    product_id=product_id,
                    action=action,
                    value=value,
                    extra=extra
                ))
                session.commit()
                return True
        except SQLAlchemyError as e:
            logger.error("행동 기록 실패: %s", type(e).__name__)
            return False

    def get_user_history(
        self,
        session: Session,
        user_id: int,
        days: int = 30,
        actions: list[ActionType] | None = None
    ) -> list[UserBehavior]:
        """사용자 행동 이력 조회"""
        query = select(UserBehavior).where(
            UserBehavior.user_id == user_id,
            UserBehavior.created_at >= datetime.now() - timedelta(days=days)
        )

        if actions:
            query = query.where(UserBehavior.action.in_(actions))

        query = query.order_by(UserBehavior.created_at.desc())

        return session.exec(query).all()

    def get_product_interactions(
        self,
        session: Session,
        product_id: int,
        days: int = 30
    ) -> dict:
        """상품 상호작용 통계"""
        behaviors = session.exec(
            select(UserBehavior).where(
                UserBehavior.product_id == product_id,
                UserBehavior.created_at >= datetime.now() - timedelta(days=days)
            )
        ).all()

        stats = {
            "views": 0,
            "carts": 0,
            "purchases": 0,
            "unique_users": set()
        }

        for b in behaviors:
            if b.action == ActionType.VIEW:
                stats["views"] += 1
            elif b.action == ActionType.CART:
                stats["carts"] += 1
            elif b.action == ActionType.PURCHASE:
                stats["purchases"] += 1
            stats["unique_users"].add(b.user_id)

        stats["unique_users"] = len(stats["unique_users"])
        return stats


behavior_collector = BehaviorCollector()
