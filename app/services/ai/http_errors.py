import logging

from fastapi import HTTPException

from app.services.ai.cost_tracker import BudgetExceeded
from app.services.ai.guard import AIQuotaExceeded
from app.services.ai.utils import AIResponseError

logger = logging.getLogger(__name__)


def ai_error_to_http(exc: Exception) -> HTTPException:
    """AI 호출 중 생긴 예외를 사용자에게 보여 줄 HTTP 오류로 바꿉니다."""
    if isinstance(exc, HTTPException):
        return exc
    if isinstance(exc, AIQuotaExceeded):
        return HTTPException(status_code=429, detail="오늘 사용할 수 있는 AI 횟수를 넘었습니다.")
    if isinstance(exc, BudgetExceeded):
        return HTTPException(status_code=503, detail="AI 사용량이 많아 잠시 쓸 수 없습니다. 나중에 다시 시도해 주세요.")
    if isinstance(exc, AIResponseError):
        return HTTPException(status_code=502, detail="AI가 답을 만들지 못했습니다. 다시 시도해 주세요.")

    # 그 밖의 오류(SDK 오류, 네트워크 등)는 내용을 보여 주지 않고 종류만 기록합니다
    logger.error("AI 호출 실패: %s", type(exc).__name__)

    return HTTPException(status_code=502, detail="AI 서비스에 문제가 생겼습니다. 잠시 후 다시 시도해 주세요.")
