import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select

from app.models import Product
from app.models.recommendation import UserBehavior, ACTION_WEIGHTS
import logging
from app.services.recommendation.embedding import EmbeddingRecommender
from app.services.recommendation.scoring import merge_scores


class ContentBasedRecommender:
    """콘텐츠 기반 추천"""

    def __init__(self):
        self.tfidf = None
        self.product_vectors = None
        self.product_ids: list[int] = []
        self.id_to_idx: dict[int, int] = {}

    def build(self, session: Session):
        """상품 벡터 구축"""
        products = session.exec(
            select(Product)
            .where(Product.is_active == True)
            .options(selectinload(Product.category))
            .order_by(Product.id)
        ).all()

        if not products:
            return

        texts = [self._product_to_text(p) for p in products]

        # 기본 토큰 규칙은 한 글자 단어를 버리므로 한 글자도 토큰으로 받습니다
        tfidf = TfidfVectorizer(max_features=1000, token_pattern=r"(?u)\b\w+\b")
        vectors = tfidf.fit_transform(texts)

        # 다 만든 뒤에 한 번에 교체
        self.tfidf = tfidf
        self.product_vectors = vectors
        self.product_ids = [p.id for p in products]
        self.id_to_idx = {pid: i for i, pid in enumerate(self.product_ids)}

    def _product_to_text(self, product: Product) -> str:
        """상품을 텍스트로 변환"""
        parts = [
            product.name,
            product.description or "",
            product.category.name if product.category else "",
        ]

        # 가격대 추가
        if product.price < 30000:
            parts.append("저가 가성비")
        elif product.price < 100000:
            parts.append("중가")
        else:
            parts.append("고가 프리미엄")

        return " ".join(parts)

    def get_similar_products(
        self,
        product_id: int,
        top_k: int = 10
    ) -> list[tuple[int, float]]:
        """유사 상품 찾기"""
        idx = self.id_to_idx.get(product_id)
        if idx is None or self.product_vectors is None:
            return []

        # 코사인 유사도
        similarities = cosine_similarity(
            self.product_vectors[idx],
            self.product_vectors
        ).flatten()

        # 자기 자신 제외
        similarities[idx] = -1

        # 상위 k개
        top_indices = np.argsort(-similarities, kind="stable")[:top_k]

        return [
            (self.product_ids[int(i)], float(similarities[i]))
            for i in top_indices
            if similarities[i] > 0
        ]

    def recommend_for_user(
        self,
        session: Session,
        user_id: int,
        top_k: int = 10
    ) -> list[tuple[int, float]]:
        """사용자 프로필 기반 추천"""
        if self.product_vectors is None:
            return []

        # 사용자가 상호작용한 상품
        behaviors = session.exec(
            select(UserBehavior)
            .where(UserBehavior.user_id == user_id)
            .order_by(UserBehavior.created_at.desc())
            .limit(50)
        ).all()

        # 사용자 프로필 벡터 (상호작용 상품의 가중 평균)
        weighted_vectors = []

        for b in behaviors:
            idx = self.id_to_idx.get(b.product_id)
            weight = ACTION_WEIGHTS.get(b.action, 0.0)
            if idx is None or weight <= 0:
                continue
            weighted_vectors.append(
                self.product_vectors[idx].toarray().flatten() * weight
            )

        if not weighted_vectors:
            return []

        # 평균 벡터
        user_profile = np.mean(weighted_vectors, axis=0).reshape(1, -1)

        # 유사도 계산
        similarities = cosine_similarity(
            user_profile,
            self.product_vectors
        ).flatten()

        # 이미 본 상품 제외
        for b in behaviors:
            idx = self.id_to_idx.get(b.product_id)
            if idx is not None:
                similarities[idx] = -1

        # 상위 k개
        top_indices = np.argsort(-similarities, kind="stable")[:top_k]

        return [
            (self.product_ids[int(i)], float(similarities[i]))
            for i in top_indices
            if similarities[i] > 0
        ]


class CategoryBasedRecommender:
    """카테고리 기반 추천"""

    def recommend_in_category(
        self,
        session: Session,
        product_id: int,
        top_k: int = 5
    ) -> list[int]:
        """같은 카테고리 상품 추천"""
        product = session.get(Product, product_id)
        if not product or not product.category_id:
            return []

        # 같은 카테고리, 비슷한 가격대
        price_min = product.price * 0.5
        price_max = product.price * 1.5

        similar = session.exec(
            select(Product)
            .where(
                Product.category_id == product.category_id,
                Product.id != product_id,
                Product.price.between(price_min, price_max),
                Product.is_active == True,
                Product.stock > 0
            )
            .order_by(Product.is_featured.desc(), Product.created_at.desc(), Product.id)
            .limit(top_k)
        ).all()

        return [p.id for p in similar]


logger = logging.getLogger(__name__)


class HybridContentRecommender:
    """하이브리드 콘텐츠 추천"""

    def __init__(self):
        self.tfidf_recommender = ContentBasedRecommender()
        self.embedding_recommender = EmbeddingRecommender()

    async def build(self, session: Session):
        """모델 구축"""
        self.tfidf_recommender.build(session)

        if not self.embedding_recommender.available:
            logger.info("OPENAI_API_KEY가 없어 임베딩 추천은 건너뜁니다")
            return

        try:
            await self.embedding_recommender.build_product_embeddings(session)
        except Exception as e:
            session.rollback()
            logger.error("임베딩 구축 실패, TF-IDF만 사용합니다: %s", type(e).__name__)

    def recommend(
        self,
        product_id: int,
        top_k: int = 10,
        tfidf_weight: float = 0.4,
        embedding_weight: float = 0.6
    ) -> list[tuple[int, float]]:
        """하이브리드 추천"""
        tfidf_results = self.tfidf_recommender.get_similar_products(product_id, top_k * 2)
        embedding_results = self.embedding_recommender.find_similar(product_id, top_k * 2)

        return merge_scores(
            [(tfidf_results, tfidf_weight), (embedding_results, embedding_weight)],
            top_k
        )


class NewProductRecommender:
    """신상품 추천 (콜드 스타트 해결)"""

    def __init__(self, embedding_recommender: EmbeddingRecommender):
        self.embedding_recommender = embedding_recommender

    async def integrate_new_product(
        self,
        session: Session,
        product_id: int
    ):
        """새 상품 임베딩을 만들어 메모리와 DB에 더합니다."""
        if not self.embedding_recommender.available:
            return  # 임베딩 키가 없으면 아무것도 하지 않습니다

        product = session.get(Product, product_id)
        if not product or not product.is_active:
            return

        await self.embedding_recommender.add_product(session, product)

    def find_similar_for_new(
        self,
        product_id: int,
        top_k: int = 10
    ) -> list[tuple[int, float]]:
        """새 상품의 유사 상품 찾기"""
        # 임베딩이 있으면 바로 유사도 계산 가능
        return self.embedding_recommender.find_similar(product_id, top_k)


def explain_recommendation(
    source_product: Product,
    recommended_product: Product
) -> str:
    """추천 이유 설명"""
    reasons = []

    # 같은 카테고리
    if (source_product.category_id is not None
            and source_product.category_id == recommended_product.category_id):
        reasons.append(f"같은 {source_product.category.name} 카테고리")

    # 비슷한 가격대
    if source_product.price > 0:
        price_diff = abs(source_product.price - recommended_product.price)
        if price_diff / source_product.price < 0.2:
            reasons.append("비슷한 가격대")

    return " / ".join(reasons) if reasons else "비슷한 상품"
