import json

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.redis import get_pubsub
from app.services.channels import Channels
from app.services.sse import SSE_HEADERS, get_sse_user_id, sse_event

router = APIRouter(prefix="/notifications", tags=["notification-stream"])


@router.get("/stream")
async def notification_stream(
    request: Request,
    user_id: int | None = Depends(get_sse_user_id)
):
    """알림 SSE 스트림: PART 05가 발행하는 Redis 채널을 그대로 브라우저에 전달"""
    if user_id is None:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")

    channel = Channels.user_notification(user_id)

    async def generate():
        pubsub = await get_pubsub()
        await pubsub.subscribe(channel)

        try:
            yield ": connected\n\n"

            while not await request.is_disconnected():
                message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=15.0)
                if message is None:
                    yield ": keepalive\n\n"  # 15초 동안 메시지가 없을 때만
                    continue

                try:
                    data = json.loads(message["data"])["data"]
                except (ValueError, KeyError, TypeError):
                    continue  # 모양이 다른 메시지는 버린다

                yield sse_event("notification", json.dumps(data, ensure_ascii=False))
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.aclose()

    return StreamingResponse(generate(), media_type="text/event-stream", headers=SSE_HEADERS)
