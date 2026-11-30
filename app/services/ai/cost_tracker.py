import calendar
import logging
from datetime import date

from app.config import settings
from app.redis import get_redis
from app.services.ai.base import AIResponse
from app.services.ai.pricing import calc_cost

logger = logging.getLogger(__name__)

RETENTION_SECONDS = 40 * 24 * 3600  # 집계는 40일 뒤에 사라집니다


class BudgetExceeded(Exception):
    """오늘의 AI 비용 한도를 넘었을 때"""


class CostTracker:
    """AI 비용 추적"""

    async def track(self, response: AIResponse) -> float:
        """비용 기록. 기록한 비용(USD)을 돌려줍니다."""
        usage = response.usage
        if usage.get("cached"):
            return 0.0

        try:
            cost = calc_cost(
                response.model, usage["input_tokens"], usage["output_tokens"]
            )
        except ValueError:
            logger.error("단가를 모르는 모델이라 비용을 기록하지 못했습니다: %s", response.model)
            return 0.0

        redis = await get_redis()
        today = date.today().isoformat()
        cost_key = f"ai_cost:{today}"
        usage_key = f"ai_usage:{today}"

        # 일별 비용 누적
        await redis.incrbyfloat(cost_key, cost)

        # 모델별 사용량 누적
        await redis.hincrby(usage_key, f"{response.model}:input", usage["input_tokens"])
        await redis.hincrby(usage_key, f"{response.model}:output", usage["output_tokens"])

        await redis.expire(cost_key, RETENTION_SECONDS)
        await redis.expire(usage_key, RETENTION_SECONDS)

        return cost

    async def get_daily_cost(self, date_str: str | None = None) -> float:
        """일별 비용 조회"""
        redis = await get_redis()
        date_str = date_str or date.today().isoformat()
        cost = await redis.get(f"ai_cost:{date_str}")

        return float(cost) if cost else 0.0

    async def get_monthly_cost(self, year: int, month: int) -> float:
        """월별 비용 조회 (그 달의 실제 날짜만 한 번에 조회)"""
        redis = await get_redis()
        days = calendar.monthrange(year, month)[1]
        keys = [f"ai_cost:{year}-{month:02d}-{day:02d}" for day in range(1, days + 1)]
        costs = await redis.mget(keys)

        return sum(float(c) for c in costs if c)

    async def check_budget(self) -> None:
        """오늘 비용이 한도를 넘었으면 BudgetExceeded를 던집니다."""
        if await self.get_daily_cost() >= settings.AI_DAILY_BUDGET_USD:
            raise BudgetExceeded("오늘의 AI 비용 한도를 넘었습니다.")


cost_tracker = CostTracker()
