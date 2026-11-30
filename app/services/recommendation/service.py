import asyncio
import logging

from sqlalchemy import desc
from sqlalchemy.orm import selectinload
from sqlmodel import Session, select, func

from app.database import engine
from app.models import Category, Product
from app.models.recommendation import UserBehavior
from app.services.ai.guard import enforce_user_quota
from app.services.recommendation.ai_recommender import AIRecommender
from app.services.recommendation.cache import RecommendationCache
from app.services.recommendation.cold_start import cold_start
from app.services.recommendation.collaborative import (
    AssociationRecommender, CollaborativeFilteringService
)
from app.services.recommendation.content_based import (
    CategoryBasedRecommender, HybridContentRecommender, explain_recommendation
)
from app.services.recommendation.scoring import merge_scores
from app.services.chatbot.ab_test import ab_test, Variant

logger = logging.getLogger(__name__)

# 함께 팔린 주문 수의 하한. 주문이 많은 쇼핑몰이면 3~5로 올립니다.
MIN_SUPPORT = 2


class RecommendationService:
    """통합 추천 서비스"""

    def __init__(self):
        self.cf_service = CollaborativeFilteringService()
        self.content_service = HybridContentRecommender()
        self.ai_recommender = AIRecommender()
        self.association = AssociationRecommender()
        self.cache = RecommendationCache()
        self.initialized = False

    async def rebuild(self):
        """추천 모델을 새로 만듭니다. 서버가 켜질 때와 정해진 주기마다 부릅니다."""
        # 협업 필터링은 행렬 계산이 무거워 이벤트 루프를 막지 않도록 스레드에서 돌립니다
        await asyncio.to_thread(self._build_cf)

        # 요청의 세션이 아니라 이 작업이 쓸 세션을 따로 엽니다
        with Session(engine) as session:
            await self.content_service.build(session)

        self.initialized = True

    def _build_cf(self):
        with Session(engine) as session:
            self.cf_service.build(session)

    # ----- 상품 정보 -----

    def _load_products(
        self,
        session: Session,
        product_ids: list[int],
        in_stock_only: bool = True
    ) -> dict[int, Product]:
        """판매 중인 상품만 번호로 찾아 돌려줍니다. 기본은 재고가 있는 상품만입니다(품절 상품은 카드에서 뺍니다)."""
        if not product_ids:
            return {}

        conditions = [Product.id.in_(product_ids), Product.is_active == True]
        if in_stock_only:
            conditions.append(Product.stock > 0)

        products = session.exec(
            select(Product)
            .where(*conditions)
            .options(selectinload(Product.images), selectinload(Product.category))
        ).all()

        return {p.id: p for p in products}

    @staticmethod
    def _card(product: Product, reason: str, **extra) -> dict:
        """추천 카드에 쓰는 값. 상세 주소가 slug라서 slug도 함께 담습니다."""
        return {
            "id": product.id,
            "slug": product.slug,
            "name": product.name,
            "price": product.price,
            "image": product.main_image,
            "reason": reason,
            **extra
        }

    # ----- 홈 -----

    async def get_home_recommendations(
        self,
        session: Session,
        user_id: int | None,
        limit: int = 10
    ) -> list[dict]:
        """홈 화면 추천"""
        cache_key = f"home:u{user_id}:{limit}" if user_id else f"home:guest:{limit}"

        # 캐시 확인 (빈 목록도 캐시일 수 있으므로 None인지 비교)
        cached = await self.cache.get(cache_key)
        if cached is not None:
            return cached

        recommendations = []
        if user_id and self.initialized:
            # 로그인 사용자: 개인화 추천
            recommendations = self._personalized_home(session, user_id, limit)

        if not recommendations:
            # 비로그인이거나 아직 행동 기록이 없는 사용자: 인기 상품
            recommendations = self._popular_products(session, limit)

        # 캐시 저장 (5분)
        await self.cache.set(cache_key, recommendations, ttl=300)

        return recommendations

    def _personalized_candidates(
        self,
        session: Session,
        user_id: int,
        limit: int
    ) -> list[tuple[int, float]]:
        """협업 필터링과 콘텐츠 기반을 합친 (상품 번호, 점수) 목록"""
        cf_results = self.cf_service.recommend(user_id, limit * 2)
        content_results = self.content_service.tfidf_recommender.recommend_for_user(
            session, user_id, limit * 2
        )

        # 척도를 맞춘 뒤 가중 합산
        return merge_scores([(cf_results, 0.6), (content_results, 0.4)], limit)

    def _personalized_home(
        self,
        session: Session,
        user_id: int,
        limit: int
    ) -> list[dict]:
        """개인화된 홈 추천"""
        ranked = self._personalized_candidates(session, user_id, limit)
        product_map = self._load_products(session, [pid for pid, _ in ranked])

        return [
            self._card(product_map[pid], "회원님의 취향에 맞는 상품", score=score)
            for pid, score in ranked
            if pid in product_map
        ]

    def _popular_products(self, session: Session, limit: int) -> list[dict]:
        """인기 상품 (비로그인·신규 사용자용). 구매 기록이 모자라면 추천 상품·최신 상품으로 채웁니다."""
        popular_ids = cold_start.get_popular_products(session, limit)
        filler_ids = cold_start.get_default_products(
            session, limit - len(popular_ids), exclude=set(popular_ids)
        ) if len(popular_ids) < limit else []

        product_map = self._load_products(session, popular_ids + filler_ids)

        cards = [
            self._card(product_map[pid], "인기 상품")
            for pid in popular_ids if pid in product_map
        ]
        cards += [
            self._card(product_map[pid], "추천 상품")
            for pid in filler_ids if pid in product_map
        ]
        return cards

    # ----- AI 추천 -----

    async def get_ai_home_recommendations(
        self,
        session: Session,
        user_id: int,
        limit: int = 3
    ) -> list[dict]:
        """후보를 AI가 다시 골라 이유를 붙인 추천. 로그인 사용자만, 결과는 1시간 캐시합니다."""
        cache_key = f"ai:u{user_id}:{limit}"
        cached = await self.cache.get(cache_key)
        if cached is not None:
            return cached

        ranked = self._personalized_candidates(session, user_id, 20)
        product_map = self._load_products(session, [pid for pid, _ in ranked])
        candidates = [self._to_ai_dict(product_map[pid]) for pid, _ in ranked if pid in product_map]
        if not candidates:
            return []

        recent_ids = session.exec(
            select(UserBehavior.product_id)
            .where(UserBehavior.user_id == user_id)
            .order_by(UserBehavior.created_at.desc())
            .limit(20)
        ).all()
        recent_ids = list(dict.fromkeys(recent_ids))[:5]
        recent_map = self._load_products(session, recent_ids, in_stock_only=False)
        recent = [self._to_ai_dict(recent_map[pid]) for pid in recent_ids if pid in recent_map]

        # AI를 실제로 부르는 때에만 횟수를 셉니다. 캐시에서 나가는 응답은 세지 않습니다.
        await enforce_user_quota(user_id)

        picks = await self.ai_recommender.recommend(
            self._build_profile(session, user_id), recent, candidates, limit
        )

        result = [
            self._card(
                product_map[p["product_id"]],
                p["reason"] or "AI가 고른 추천 상품",
                score=p["score"]
            )
            for p in picks
        ]
        await self.cache.set(cache_key, result, ttl=3600)

        return result

    @staticmethod
    def _to_ai_dict(product: Product) -> dict:
        return {
            "id": product.id,
            "name": product.name,
            "price": product.price,
            "category": product.category.name if product.category else "",
            "description": product.description or ""
        }

    @staticmethod
    def _build_profile(session: Session, user_id: int) -> dict:
        """행동 기록에서 취향을 뽑습니다(이름 같은 개인 정보는 쓰지 않습니다)."""
        rows = session.exec(
            select(Category.name, func.count(UserBehavior.id))
            .join(Product, Product.category_id == Category.id)
            .join(UserBehavior, UserBehavior.product_id == Product.id)
            .where(UserBehavior.user_id == user_id)
            .group_by(Category.name)
            .order_by(desc(func.count(UserBehavior.id)), Category.name)
            .limit(3)
        ).all()

        avg_price = session.exec(
            select(func.avg(Product.price))
            .join(UserBehavior, UserBehavior.product_id == Product.id)
            .where(UserBehavior.user_id == user_id)
        ).one()

        profile = {"preferred_categories": [name for name, _ in rows]}
        if avg_price:
            profile["price_range"] = f"평균 {int(avg_price):,}원대"

        return profile

    # ----- 상품 상세 -----

    async def get_similar_products(
        self,
        session: Session,
        product_id: int,
        limit: int = 5
    ) -> list[dict]:
        """유사 상품 추천"""
        cache_key = f"similar:p{product_id}:{limit}"

        cached = await self.cache.get(cache_key)
        if cached is not None:
            return cached

        # 기준 상품은 품절이어도 됩니다. 품절 상품의 상세 화면에도 비슷한 상품은 보여 줍니다.
        source_map = self._load_products(session, [product_id], in_stock_only=False)
        source = source_map.get(product_id)
        if source is None:
            return []

        # 콘텐츠 기반 유사 상품. 모델이 아직 없으면 같은 카테고리 상품으로 대신합니다
        similar = self.content_service.recommend(product_id, limit)
        if not similar:
            ids = CategoryBasedRecommender().recommend_in_category(session, product_id, limit)
            similar = [(pid, 0.0) for pid in ids]

        product_map = self._load_products(session, [pid for pid, _ in similar])

        result = [
            self._card(
                product_map[pid],
                explain_recommendation(source, product_map[pid]),
                similarity=score
            )
            for pid, score in similar
            if pid in product_map
        ]

        await self.cache.set(cache_key, result, ttl=3600)  # 1시간

        return result

    async def get_frequently_bought_together(
        self,
        session: Session,
        product_id: int,
        limit: int = 3
    ) -> list[dict]:
        """함께 구매한 상품"""
        cache_key = f"together:p{product_id}:{limit}"

        cached = await self.cache.get(cache_key)
        if cached is not None:
            return cached

        # 없는 상품 번호는 캐시에 남기지 않습니다(번호를 바꿔 가며 부르면 키가 끝없이 쌓입니다)
        if product_id not in self._load_products(session, [product_id], in_stock_only=False):
            return []

        results = self.association.get_frequently_bought_together(
            session, product_id, min_support=MIN_SUPPORT, top_k=limit
        )
        product_map = self._load_products(session, [pid for pid, _ in results])

        cards = [
            self._card(product_map[pid], "함께 많이 구매한 상품", count=count)
            for pid, count in results
            if pid in product_map
        ]
        await self.cache.set(cache_key, cards, ttl=1800)

        return cards

    # ----- 장바구니 -----

    async def get_cart_recommendations(
        self,
        session: Session,
        cart_product_ids: list[int],
        limit: int = 5
    ) -> list[dict]:
        """장바구니 상품과 자주 함께 팔린 상품. 이미 담은 상품은 뺍니다."""
        in_cart = set(cart_product_ids)
        seen, unique = set(), []

        for product_id in cart_product_ids[:3]:  # 최대 3개 상품 기준
            for card in await self.get_frequently_bought_together(session, product_id, 2):
                if card["id"] not in seen and card["id"] not in in_cart:
                    seen.add(card["id"])
                    unique.append(card)

        return unique[:limit]


# 전역 인스턴스
recommendation_service = RecommendationService()


# 홈 추천 실험: 규칙 기반 추천(rule)과 AI가 다시 고른 추천(ai)
ab_test.add_experiment(
    "home_recommendation",
    [Variant("rule", {"ai": False}), Variant("ai", {"ai": True})]
)
