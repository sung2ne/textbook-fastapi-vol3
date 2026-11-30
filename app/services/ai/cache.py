import hashlib
import json

from app.redis import get_redis


class AIResponseCache:
    """AI 응답 캐시"""

    def __init__(self, ttl: int = 3600):  # 기본 1시간
        self.ttl = ttl

    def _make_key(
        self,
        messages: list[dict],
        system: str | None,
        model: str,
        max_tokens: int
    ) -> str:
        """캐시 키 생성"""
        data = {
            "messages": messages,
            "system": system,
            "model": model,
            "max_tokens": max_tokens
        }
        content = json.dumps(data, sort_keys=True, ensure_ascii=False)
        return f"ai_cache:{hashlib.sha256(content.encode()).hexdigest()}"

    async def get(
        self,
        messages: list[dict],
        system: str | None,
        model: str,
        max_tokens: int
    ) -> str | None:
        """캐시에서 응답 조회"""
        key = self._make_key(messages, system, model, max_tokens)
        redis = await get_redis()
        return await redis.get(key)

    async def set(
        self,
        messages: list[dict],
        system: str | None,
        model: str,
        max_tokens: int,
        response: str
    ):
        """캐시에 응답 저장 (TTL이 지나면 사라집니다)"""
        key = self._make_key(messages, system, model, max_tokens)
        redis = await get_redis()
        await redis.setex(key, self.ttl, response)


ai_cache = AIResponseCache()
