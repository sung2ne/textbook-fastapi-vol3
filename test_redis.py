import asyncio
import redis.asyncio as redis


async def test_redis():
    # 연결
    client = redis.from_url("redis://localhost:6379")

    # 기본 명령어
    await client.set("test_key", "hello")
    value = await client.get("test_key")
    print(f"GET test_key: {value.decode()}")

    # 삭제
    await client.delete("test_key")

    # 연결 종료 (close()는 사용 중단되어 aclose()를 씁니다)
    await client.aclose()

    print("✓ Redis 연결 성공!")


if __name__ == "__main__":
    asyncio.run(test_redis())
