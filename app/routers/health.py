import asyncio
import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlmodel import Session

from app.database import engine
from app.redis import get_redis

logger = logging.getLogger(__name__)

router = APIRouter(tags=["health"])


def _check_database() -> None:
    with Session(engine) as db:
        db.exec(text("SELECT 1"))


@router.get("/health/ready")
async def readiness_check():
    """DB와 Redis에 연결되는지 확인한다. 하나라도 안 되면 503"""
    checks = {}

    try:
        await asyncio.to_thread(_check_database)  # 연결이 막혀도 이벤트 루프를 막지 않는다
        checks["database"] = "ok"
    except Exception as e:
        logger.error("준비 상태 확인: DB 연결 실패 (%s)", type(e).__name__)
        checks["database"] = "error"

    try:
        client = await get_redis()
        await asyncio.wait_for(client.ping(), timeout=3)
        checks["redis"] = "ok"
    except Exception as e:
        logger.error("준비 상태 확인: Redis 연결 실패 (%s)", type(e).__name__)
        checks["redis"] = "error"

    all_ok = all(v == "ok" for v in checks.values())

    return JSONResponse(
        {"status": "ready" if all_ok else "not_ready", "checks": checks},
        status_code=200 if all_ok else 503,
    )
