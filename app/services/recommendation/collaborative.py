import numpy as np
from sklearn.metrics.pairwise import cosine_similarity
from sqlmodel import Session
from app.services.recommendation.matrix import UserProductMatrix
from sqlalchemy import desc
from sqlmodel import select, func
from app.models import Order, OrderItem, OrderStatus
from app.models.recommendation import UserBehavior, ActionType
from datetime import datetime
from app.services.recommendation.matrix import TimeWeightedMatrix
from app.services.recommendation.scoring import merge_scores


class UserBasedCF:
    """사용자 기반 협업 필터링"""

    def __init__(self, matrix: UserProductMatrix):
        self.matrix = matrix
        self.similarity_matrix = None

    def compute_similarity(self):
        """사용자 간 코사인 유사도 계산. 사용자 수 x 사용자 수 크기의 밀집 배열이 만들어집니다."""
        if self.matrix.matrix is None:  # 행동 기록이 아직 없음
            return
        self.similarity_matrix = cosine_similarity(self.matrix.matrix)

    def get_similar_users(
        self,
        user_id: int,
        top_k: int = 10
    ) -> list[tuple[int, float]]:
        """유사한 사용자 찾기"""
        if self.similarity_matrix is None or user_id not in self.matrix.user_index:
            return []

        user_idx = self.matrix.user_index[user_id]

        # 원본을 고치지 않도록 복사한 뒤 자기 자신을 뺍니다
        similarities = self.similarity_matrix[user_idx].copy()
        similarities[user_idx] = -1

        # 유사도가 큰 순서로 상위 k명 (같은 값이면 번호가 작은 쪽이 먼저)
        top_indices = np.argsort(-similarities, kind="stable")[:top_k]

        return [
            (self.matrix.index_to_user[int(idx)], float(similarities[idx]))
            for idx in top_indices
            if similarities[idx] > 0
        ]

    def recommend(
        self,
        user_id: int,
        top_k: int = 10,
        exclude_interacted: bool = True
    ) -> list[tuple[int, float]]:
        """상품 추천. 이미 조회·구매한 상품은 기본으로 뺍니다."""
        similar_users = self.get_similar_users(user_id, top_k=20)

        if not similar_users:
            return []

        # 사용자 벡터
        user_vector = self.matrix.get_user_vector(user_id)
        if user_vector is None:
            return []

        # 이미 상호작용한 상품
        interacted = set(
            self.matrix.index_to_product[i]
            for i, v in enumerate(user_vector) if v > 0
        )

        # 유사 사용자들의 선호도 가중 합산: 점수 = 유사도 x 그 사용자의 관심 크기
        scores = np.zeros(len(self.matrix.product_index))

        for similar_user_id, similarity in similar_users:
            similar_vector = self.matrix.get_user_vector(similar_user_id)
            if similar_vector is not None:
                scores += similarity * similar_vector

        # 추천 목록 생성
        recommendations = []
        for product_idx in np.argsort(-scores, kind="stable"):
            product_id = self.matrix.index_to_product[int(product_idx)]

            if exclude_interacted and product_id in interacted:
                continue

            if scores[product_idx] > 0:
                recommendations.append((product_id, float(scores[product_idx])))

            if len(recommendations) >= top_k:
                break

        return recommendations


class ItemBasedCF:
    """아이템 기반 협업 필터링"""

    def __init__(self, matrix: UserProductMatrix):
        self.matrix = matrix
        self.similarity_matrix = None

    def compute_similarity(self):
        """상품 간 유사도 계산"""
        if self.matrix.matrix is None:
            return
        # 상품 벡터를 행으로 놓기 위해 전치합니다
        item_matrix = self.matrix.matrix.T
        self.similarity_matrix = cosine_similarity(item_matrix)

    def get_similar_products(
        self,
        product_id: int,
        top_k: int = 10
    ) -> list[tuple[int, float]]:
        """유사 상품 찾기"""
        if self.similarity_matrix is None or product_id not in self.matrix.product_index:
            return []

        product_idx = self.matrix.product_index[product_id]
        similarities = self.similarity_matrix[product_idx].copy()

        # 자기 자신 제외
        similarities[product_idx] = -1

        # 상위 k개
        top_indices = np.argsort(-similarities, kind="stable")[:top_k]

        return [
            (self.matrix.index_to_product[int(idx)], float(similarities[idx]))
            for idx in top_indices
            if similarities[idx] > 0
        ]

    def recommend(
        self,
        user_id: int,
        top_k: int = 10
    ) -> list[tuple[int, float]]:
        """사용자에게 상품 추천"""
        user_vector = self.matrix.get_user_vector(user_id)
        if user_vector is None:
            return []

        # 사용자가 상호작용한 상품들
        interacted_products = [
            (self.matrix.index_to_product[i], v)
            for i, v in enumerate(user_vector) if v > 0
        ]

        # 각 상품의 유사 상품 점수 합산
        scores = {}
        interacted_ids = set(p[0] for p in interacted_products)

        for product_id, weight in interacted_products:
            similar = self.get_similar_products(product_id, top_k=20)

            for similar_id, similarity in similar:
                if similar_id in interacted_ids:
                    continue

                if similar_id not in scores:
                    scores[similar_id] = 0
                scores[similar_id] += weight * similarity

        # 정렬 및 반환 (점수가 같으면 상품 번호가 작은 쪽이 먼저)
        sorted_items = sorted(
            scores.items(),
            key=lambda x: (-x[1], x[0])
        )

        return [(pid, float(score)) for pid, score in sorted_items[:top_k]]


# 결제가 끝난 주문 상태
PAID_STATUSES = (
    OrderStatus.PAID, OrderStatus.PREPARING,
    OrderStatus.SHIPPING, OrderStatus.DELIVERED
)


class AssociationRecommender:
    """연관 상품 추천"""

    def get_frequently_bought_together(
        self,
        session: Session,
        product_id: int,
        min_support: int = 3,
        top_k: int = 5
    ) -> list[tuple[int, int]]:
        """함께 자주 구매된 상품. min_support는 함께 팔린 주문 수의 하한입니다."""
        # 이 상품이 들어 있는 결제 완료 주문
        order_ids = session.exec(
            select(OrderItem.order_id)
            .join(Order, Order.id == OrderItem.order_id)
            .where(
                OrderItem.product_id == product_id,
                Order.status.in_(PAID_STATUSES)
            )
        ).all()

        if not order_ids:
            return []

        # 같은 주문의 다른 상품을 주문 수로 셉니다
        co_products = session.exec(
            select(
                OrderItem.product_id,
                func.count(func.distinct(OrderItem.order_id)).label("order_count")
            )
            .where(
                OrderItem.order_id.in_(order_ids),
                OrderItem.product_id != product_id
            )
            .group_by(OrderItem.product_id)
            .having(func.count(func.distinct(OrderItem.order_id)) >= min_support)
            .order_by(desc("order_count"), OrderItem.product_id)
            .limit(top_k)
        ).all()

        return [(r[0], r[1]) for r in co_products]

    def get_also_viewed(
        self,
        session: Session,
        product_id: int,
        top_k: int = 5
    ) -> list[tuple[int, int]]:
        """이 상품을 본 사람이 함께 본 상품"""
        # 이 상품을 본 사용자
        user_ids = session.exec(
            select(UserBehavior.user_id)
            .where(
                UserBehavior.product_id == product_id,
                UserBehavior.action == ActionType.VIEW
            )
            .distinct()
        ).all()

        if not user_ids:
            return []

        # 같은 사용자가 본 다른 상품
        also_viewed = session.exec(
            select(
                UserBehavior.product_id,
                func.count(UserBehavior.id).label("view_count")
            )
            .where(
                UserBehavior.user_id.in_(user_ids),
                UserBehavior.action == ActionType.VIEW,
                UserBehavior.product_id != product_id
            )
            .group_by(UserBehavior.product_id)
            .order_by(desc("view_count"), UserBehavior.product_id)
            .limit(top_k)
        ).all()

        return [(r[0], r[1]) for r in also_viewed]


class NormalizedCF:
    """정규화된 협업 필터링"""

    def normalize_by_popularity(
        self,
        scores: dict[int, float],
        session: Session
    ) -> dict[int, float]:
        """인기도로 정규화"""
        if not scores:
            return {}

        # 상품별 구매 수를 한 번의 쿼리로 셉니다
        rows = session.exec(
            select(UserBehavior.product_id, func.count(UserBehavior.id))
            .where(
                UserBehavior.action == ActionType.PURCHASE,
                UserBehavior.product_id.in_(list(scores))
            )
            .group_by(UserBehavior.product_id)
        ).all()
        popularity = dict(rows)

        max_pop = max(popularity.values(), default=1)

        normalized = {}
        for product_id, score in scores.items():
            pop = popularity.get(product_id, 0)
            # IDF와 비슷한 꼴: 많이 팔린 상품일수록 가중치가 작아집니다
            idf = np.log(max_pop / (pop + 1)) + 1
            normalized[product_id] = score * float(idf)

        return normalized


class CollaborativeFilteringService:
    """통합 협업 필터링 서비스"""

    def __init__(self):
        self.matrix: UserProductMatrix | None = None
        self.user_cf: UserBasedCF | None = None
        self.item_cf: ItemBasedCF | None = None
        self.last_updated: datetime | None = None

    @property
    def is_ready(self) -> bool:
        return self.user_cf is not None and self.item_cf is not None

    def build(self, session: Session):
        """모델 구축. 계산이 오래 걸리므로 호출하는 쪽이 스레드에서 돌립니다."""
        matrix = TimeWeightedMatrix(half_life_days=30)
        matrix.build(session, days=90)

        user_cf = UserBasedCF(matrix)
        user_cf.compute_similarity()

        item_cf = ItemBasedCF(matrix)
        item_cf.compute_similarity()

        # 다 만든 뒤에 한 번에 교체
        self.matrix, self.user_cf, self.item_cf = matrix, user_cf, item_cf
        self.last_updated = datetime.now()

    def recommend(
        self,
        user_id: int,
        top_k: int = 10,
        method: str = "hybrid"
    ) -> list[tuple[int, float]]:
        """추천"""
        if not self.is_ready:
            return []

        if method == "user":
            return self.user_cf.recommend(user_id, top_k)
        elif method == "item":
            return self.item_cf.recommend(user_id, top_k)

        # 하이브리드: 두 방식을 척도를 맞춰 결합
        user_recs = self.user_cf.recommend(user_id, top_k * 2)
        item_recs = self.item_cf.recommend(user_id, top_k * 2)

        return merge_scores([(user_recs, 0.4), (item_recs, 0.6)], top_k)


cf_service = CollaborativeFilteringService()
