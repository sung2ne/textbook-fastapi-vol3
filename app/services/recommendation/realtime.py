import logging

from app.services.recommendation.cache import RecommendationCache

logger = logging.getLogger(__name__)


class RealtimeRecommendationUpdater:
    """실시간 추천 업데이트. 캐시를 지우지 못해도 장바구니·결제 요청은 깨뜨리지 않습니다."""

    def __init__(self):
        self.cache = RecommendationCache()

    async def on_user_action(
        self,
        user_id: int,
        product_id: int,
        action: str
    ):
        """사용자 행동 발생 시"""
        try:
            # 사용자 캐시 무효화
            await self.cache.invalidate_user(user_id)

            # 구매인 경우 상품 캐시도 무효화
            if action == "purchase":
                await self.cache.invalidate_product(product_id)
        except Exception as e:
            logger.error("추천 캐시 무효화 실패: %s", type(e).__name__)

    async def on_purchase(self, user_id: int, product_ids: list[int]):
        """결제가 끝났을 때. 사용자 캐시는 한 번만, 상품 캐시는 상품마다 한 번씩 지웁니다."""
        try:
            await self.cache.invalidate_user(user_id)
            for product_id in set(product_ids):
                await self.cache.invalidate_product(product_id)
        except Exception as e:
            logger.error("추천 캐시 무효화 실패: %s", type(e).__name__)

    async def on_product_update(self, product_id: int):
        """상품 정보 변경 시"""
        await self.cache.invalidate_product(product_id)


realtime_updater = RealtimeRecommendationUpdater()
