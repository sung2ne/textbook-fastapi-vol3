import asyncio

from fastapi import APIRouter, Depends, Request, Response

from app.dependencies import get_templates
from app.services.content_generation.seo_meta import published_description

router = APIRouter(prefix="/products", tags=["product-ai"])


@router.get("/{product_id}/ai-summary")
async def ai_summary(
    request: Request,
    product_id: int,
    templates=Depends(get_templates)
):
    """게시된 AI 설명 요약(HTML 조각). 게시된 것이 없으면 204."""
    # 동기 DB 읽기라서 스레드로 보냅니다(async 함수에서 직접 부르면 이벤트 루프가 막힙니다)
    description = await asyncio.to_thread(published_description, product_id)
    if not description:
        return Response(status_code=204)

    return templates.TemplateResponse(request, "partials/ai_summary.html", {"description": description})
