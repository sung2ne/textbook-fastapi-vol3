import asyncio
import json
import logging
from typing import Awaitable, Callable

from app.redis import get_pubsub, publish as redis_publish

logger = logging.getLogger(__name__)

Callback = Callable[[dict], Awaitable[None]]


class PubSubManager:
    """채널별 구독 태스크를 관리합니다 (서버 프로세스 하나에 하나)"""

    def __init__(self):
        self.subscriptions: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()

    async def subscribe(self, channel: str, callback: Callback):
        """채널을 구독하고, 메시지마다 callback(data)를 부릅니다. 이미 구독 중이면 그대로 둡니다."""
        if channel in self.subscriptions:
            return

        async with self._lock:
            if channel in self.subscriptions:  # 기다리는 사이 다른 요청이 먼저 만들었다
                return

            pubsub = await get_pubsub()
            await pubsub.subscribe(channel)

            task = asyncio.create_task(self._listen(pubsub, channel, callback))
            self.subscriptions[channel] = task
            task.add_done_callback(lambda t, ch=channel: self._forget(ch, t))

            # create_task()만으로는 태스크가 바로 실행되지 않는다. 시작하기 전에 취소되면
            # _listen()의 finally가 실행되지 않아 구독이 Redis에 남으므로, 한 번 양보해 시작시킨다
            await asyncio.sleep(0)

    def unsubscribe(self, channel: str):
        """구독을 끝냅니다. 목록에서 먼저 빼고 취소하므로, 곧바로 다시 구독해도 서로 간섭하지 않습니다."""
        task = self.subscriptions.pop(channel, None)
        if task:
            task.cancel()

    def _forget(self, channel: str, task: asyncio.Task):
        """태스크가 끝나면 목록에서 지웁니다 (오류로 죽은 구독이 남아 있으면 다시 구독할 수 없다)"""
        if self.subscriptions.get(channel) is task:
            del self.subscriptions[channel]
        if not task.cancelled() and task.exception():
            logger.error("구독이 끝났습니다: %s (%r)", channel, task.exception())

    async def _listen(self, pubsub, channel: str, callback: Callback):
        try:
            async for message in pubsub.listen():
                if message["type"] != "message":
                    continue
                try:
                    await callback(json.loads(message["data"]))
                except Exception:
                    # 메시지 하나가 잘못되어도 구독 전체가 끝나지 않게 한다
                    logger.exception("Pub/Sub 메시지 처리 실패: %s", channel)
        finally:
            # 취소되거나 오류로 끝나도 연결은 풀에 돌려준다
            try:
                await pubsub.unsubscribe(channel)
                await pubsub.aclose()
            except Exception:
                logger.warning("구독 연결 정리 실패: %s", channel)

    async def publish(self, channel: str, data: dict) -> int:
        """채널에 메시지(dict)를 JSON으로 발행합니다."""
        return await redis_publish(channel, json.dumps(data, ensure_ascii=False))

    async def close_all(self):
        """모든 구독을 끝내고 연결이 정리될 때까지 기다립니다."""
        tasks = list(self.subscriptions.values())
        for channel in list(self.subscriptions):
            self.unsubscribe(channel)
        await asyncio.gather(*tasks, return_exceptions=True)


# 전역 인스턴스
pubsub_manager = PubSubManager()
