import asyncio
import logging

from app.services.recommendation.service import recommendation_service

logger = logging.getLogger(__name__)

REBUILD_INTERVAL_SECONDS = 24 * 3600
RETRY_SECONDS = 60


async def rebuild_loop(interval: int = REBUILD_INTERVAL_SECONDS):
    """서버가 켜질 때 한 번, 그다음 interval초마다 추천 모델을 다시 만듭니다."""
    while True:
        wait = interval
        try:
            await recommendation_service.rebuild()
            logger.info("추천 모델 재구축 완료")
        except Exception as e:
            # 한 번 실패해도 반복은 이어지고, 1분 뒤에 다시 시도합니다.
            # 로그에는 오류의 종류만 남깁니다.
            logger.error("추천 모델 재구축 실패: %s", type(e).__name__)
            wait = RETRY_SECONDS

        await asyncio.sleep(wait)
