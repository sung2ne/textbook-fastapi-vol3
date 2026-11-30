import asyncio
import redis.asyncio as redis


async def publisher(client: redis.Redis):
    """메시지 발행"""
    for i in range(5):
        await asyncio.sleep(1)
        message = f"메시지 {i + 1}"
        await client.publish("test_channel", message)
        print(f"[발행] {message}")


async def subscriber(client: redis.Redis):
    """메시지 5개를 받고 구독을 마칩니다"""
    pubsub = client.pubsub()
    await pubsub.subscribe("test_channel")

    received = 0
    async for message in pubsub.listen():
        if message["type"] == "message":
            print(f"[수신] {message['data']}")
            received += 1
            if received == 5:
                break

    # 구독을 해제하고 연결을 닫습니다
    await pubsub.unsubscribe("test_channel")
    await pubsub.aclose()


async def main():
    client = redis.from_url("redis://localhost:6379", decode_responses=True)

    # 구독자와 발행자 동시 실행
    await asyncio.gather(
        subscriber(client),
        publisher(client)
    )
    await client.aclose()


if __name__ == "__main__":
    asyncio.run(main())
