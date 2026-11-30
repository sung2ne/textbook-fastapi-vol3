import redis.asyncio as redis
from app.config import settings

# 전역 Redis 클라이언트
redis_client: redis.Redis | None = None


async def get_redis() -> redis.Redis:
    """Redis 클라이언트를 반환합니다."""
    global redis_client

    if redis_client is None:
        redis_client = redis.from_url(
            settings.REDIS_URL,
            encoding="utf-8",
            decode_responses=True
        )

    return redis_client


async def close_redis():
    """Redis 연결을 종료합니다."""
    global redis_client

    if redis_client is not None:
        await redis_client.aclose()
        redis_client = None


async def publish(channel: str, message: str) -> int:
    """채널에 메시지를 발행하고, 메시지를 받은 구독자 수를 돌려줍니다."""
    client = await get_redis()
    return await client.publish(channel, message)


async def get_pubsub() -> redis.client.PubSub:
    """구독 전용 PubSub 객체를 만듭니다."""
    client = await get_redis()
    return client.pubsub()
