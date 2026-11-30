import asyncio
import logging

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlmodel import Session

from app.database import engine
from app.dependencies import get_templates
from app.services.recommendation.service import recommendation_service
from app.services.sse import SSE_HEADERS, get_sse_user_id, sse_event
from app.templating import templates as jinja

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/recommendations", tags=["recommendations-live"])

PUSH_INTERVAL = 30  # 초


@router.get("/stream")
async def stream_recommendations(
    limit: int = Query(default=8, ge=1, le=12),
    user_id: int | None = Depends(get_sse_user_id)
):
    """추천 카드 HTML을 30초마다 밀어 보내는 SSE 스트림"""
    card_template = jinja.env.get_template("partials/recommendation_card.html")

    async def generate():
        while True:
            try:
                # 조회하는 동안만 세션을 연다. 기다리는 동안에는 DB 연결이 없다.
                with Session(engine) as session:
                    cards = await recommendation_service.get_home_recommendations(
                        session=session, user_id=user_id, limit=limit
                    )
                html = card_template.render(recommendations=cards, current_user=bool(user_id))
                yield sse_event("recommendation", html)
            except Exception as e:
                logger.warning("실시간 추천 갱신 실패: %s", type(e).__name__)

            await asyncio.sleep(PUSH_INTERVAL)

    return StreamingResponse(generate(), media_type="text/event-stream", headers=SSE_HEADERS)


@router.get("/live")
async def live_page(request: Request, templates=Depends(get_templates)):
    """실시간 추천 화면"""
    return templates.TemplateResponse(request, "recommendation_live.html", {})
