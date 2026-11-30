import logging
import time

logger = logging.getLogger(__name__)


class TimingMiddleware:
    """응답이 시작될 때까지 걸린 시간을 X-Process-Time 헤더로 알리고, 느린 요청을 기록합니다."""

    def __init__(self, app, slow_seconds: float = 1.0):
        self.app = app
        self.slow_seconds = slow_seconds

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        start = time.perf_counter()

        async def send_with_timing(message):
            if message["type"] == "http.response.start":
                elapsed = time.perf_counter() - start
                message["headers"] = [*message.get("headers", []), (b"x-process-time", f"{elapsed:.3f}".encode())]

                if elapsed > self.slow_seconds:
                    # 번호가 든 실제 경로가 아니라 라우트의 경로 템플릿을 남긴다
                    route = scope.get("route")
                    logger.warning(
                        "느린 요청: %s %s %.2fs", scope["method"], getattr(route, "path", "unknown"), elapsed
                    )
            await send(message)

        await self.app(scope, receive, send_with_timing)
