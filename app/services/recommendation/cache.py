import json

from app.redis import get_redis


class RecommendationCache:
    """추천 캐시"""

    PREFIX = "rec:"

    async def get(self, key: str) -> list | None:
        """캐시 조회. 없으면 None입니다. 빈 목록([])도 저장된 값이므로 None과 구별해야 합니다."""
        redis = await get_redis()
        data = await redis.get(f"{self.PREFIX}{key}")

        if data is not None:
            return json.loads(data)
        return None

    async def set(self, key: str, value: list, ttl: int = 300):
        """캐시 저장"""
        redis = await get_redis()
        await redis.setex(
            f"{self.PREFIX}{key}",
            ttl,
            json.dumps(value, ensure_ascii=False)
        )

    async def _delete_matching(self, pattern: str):
        redis = await get_redis()

        cursor = 0
        while True:
            cursor, keys = await redis.scan(cursor, match=pattern)
            if keys:
                await redis.delete(*keys)
            if cursor == 0:
                break

    async def invalidate_user(self, user_id: int):
        """사용자 캐시 무효화: home:u{번호}:…, ai:u{번호}:… 키"""
        await self._delete_matching(f"{self.PREFIX}*:u{user_id}:*")

    async def invalidate_product(self, product_id: int):
        """상품 캐시 무효화: similar:p{번호}:…, together:p{번호}:… 키"""
        await self._delete_matching(f"{self.PREFIX}*:p{product_id}:*")
