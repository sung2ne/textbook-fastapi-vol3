from datetime import datetime, timedelta

import numpy as np
from scipy.sparse import csr_matrix
from sqlmodel import Session, select

from app.models.recommendation import UserBehavior, ACTION_WEIGHTS


class UserProductMatrix:
    """사용자-상품 상호작용 행렬 (행: 사용자, 열: 상품)"""

    def __init__(self):
        self.matrix = None  # 행동이 하나도 없으면 None
        self.user_index = {}  # user_id -> 행 번호
        self.product_index = {}  # product_id -> 열 번호
        self.index_to_user = {}
        self.index_to_product = {}

    def behavior_weight(self, behavior: UserBehavior) -> float:
        """행동 하나가 행렬에 더하는 값. 가중치 표에 없는 행동은 0이라 들어가지 않습니다."""
        return ACTION_WEIGHTS.get(behavior.action, 0.0)

    def build(self, session: Session, days: int = 90):
        """행렬 구축"""
        behaviors = session.exec(
            select(UserBehavior).where(
                UserBehavior.created_at >= datetime.now() - timedelta(days=days)
            )
        ).all()

        # 사용자별·상품별로 가중치를 더합니다
        interaction_scores = {}
        for b in behaviors:
            weight = self.behavior_weight(b)
            if weight <= 0:
                continue
            key = (b.user_id, b.product_id)
            interaction_scores[key] = interaction_scores.get(key, 0.0) + weight

        if not interaction_scores:
            return self

        # 번호 매핑. 정렬해 두면 같은 데이터에서 항상 같은 행렬이 나옵니다
        users = sorted({u for u, _ in interaction_scores})
        products = sorted({p for _, p in interaction_scores})

        self.user_index = {uid: i for i, uid in enumerate(users)}
        self.product_index = {pid: i for i, pid in enumerate(products)}
        self.index_to_user = {i: uid for uid, i in self.user_index.items()}
        self.index_to_product = {i: pid for pid, i in self.product_index.items()}

        rows, cols, data = [], [], []
        for (user_id, product_id), score in interaction_scores.items():
            rows.append(self.user_index[user_id])
            cols.append(self.product_index[product_id])
            data.append(score)

        # 대부분의 칸이 비어 있어서 0이 아닌 값만 저장하는 희소 행렬을 씁니다
        self.matrix = csr_matrix(
            (data, (rows, cols)),
            shape=(len(users), len(products))
        )

        return self

    def get_user_vector(self, user_id: int) -> np.ndarray | None:
        """사용자 벡터 조회"""
        if self.matrix is None or user_id not in self.user_index:
            return None
        idx = self.user_index[user_id]
        return self.matrix[idx].toarray().flatten()

    def get_product_vector(self, product_id: int) -> np.ndarray | None:
        """상품 벡터 조회"""
        if self.matrix is None or product_id not in self.product_index:
            return None
        idx = self.product_index[product_id]
        return self.matrix[:, idx].toarray().flatten()


def time_decay_weight(
    created_at: datetime,
    half_life_days: float = 30
) -> float:
    """시간 감쇠 가중치: 반감기마다 절반으로 줄어듭니다."""
    days_ago = max((datetime.now() - created_at).total_seconds() / 86400, 0)
    return 0.5 ** (days_ago / half_life_days)


class TimeWeightedMatrix(UserProductMatrix):
    """시간 가중치가 적용된 행렬"""

    def __init__(self, half_life_days: float = 30):
        super().__init__()
        self.half_life_days = half_life_days

    def behavior_weight(self, behavior: UserBehavior) -> float:
        base = super().behavior_weight(behavior)
        return base * time_decay_weight(behavior.created_at, self.half_life_days)
