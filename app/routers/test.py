import asyncio

from fastapi import APIRouter, Depends

from app.dependencies import get_current_admin_user
from app.redis import publish, get_pubsub

# 관리자만 쓸 수 있다 (연동 확인용이라 배포 전에 지운다)
router = APIRouter(
    prefix="/test",
    tags=["test"],
    dependencies=[Depends(get_current_admin_user)]
)


@router.post("/publish")
async def test_publish(channel: str, message: str):
    """테스트 메시지 발행"""
    receivers = await publish(channel, message)
    return {
        "status": "published",
        "channel": channel,
        "message": message,
        "receivers": receivers
    }


@router.get("/subscribe/{channel}")
async def test_subscribe(channel: str):
    """테스트 구독 (5초간 대기)"""
    pubsub = await get_pubsub()
    await pubsub.subscribe(channel)

    messages = []

    async def listen():
        async for msg in pubsub.listen():
            if msg["type"] == "message":
                messages.append(msg["data"])
                if len(messages) >= 3:  # 최대 3개
                    break

    try:
        await asyncio.wait_for(listen(), timeout=5.0)
    except asyncio.TimeoutError:
        pass
    finally:
        await pubsub.unsubscribe(channel)
        await pubsub.aclose()  # 연결을 풀에 돌려준다

    return {"messages": messages}
