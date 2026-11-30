import asyncio
import logging

from app.services.content_generation.description import ProductDescriptionGenerator

logger = logging.getLogger(__name__)


class BatchDescriptionGenerator:
    """배치 설명 생성"""

    async def generate_batch(
        self,
        product_ids: list[int],
        user_id: int,
        tone: str = "friendly"
    ) -> dict[int, int]:
        """상품마다 설명을 만들어 {상품 번호: 콘텐츠 번호}를 돌려줍니다. 실패한 상품은 빠집니다."""
        generator = ProductDescriptionGenerator()
        results: dict[int, int] = {}

        # 동시 처리 (최대 5개)
        semaphore = asyncio.Semaphore(5)

        async def generate_one(pid: int):
            async with semaphore:
                try:
                    content_id, _ = await generator.generate(pid, user_id, tone)
                    results[pid] = content_id
                except Exception as e:
                    logger.warning("상품 %s 설명 생성 실패: %s", pid, type(e).__name__)

        await asyncio.gather(*[generate_one(pid) for pid in dict.fromkeys(product_ids)])

        return results
