import logging
from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field

from app.models import User
from app.models.content_generation import ContentType
from app.routers.review_admin import get_api_admin
from app.services.ai.http_errors import ai_error_to_http
from app.services.content_generation.batch import BatchDescriptionGenerator
from app.services.content_generation.common import ProductNotFound, find_content
from app.services.content_generation.description import ProductDescriptionGenerator

logger = logging.getLogger(__name__)

router = APIRouter(
    prefix="/admin/content",
    tags=["content-admin"],
    dependencies=[Depends(get_api_admin)]
)

Tone = Literal["friendly", "formal", "casual", "luxury"]


async def run_ai(coro):
    """생성기를 실행하고, 생긴 예외를 사용자에게 보여 줄 HTTP 오류로 바꿉니다."""
    try:
        return await coro
    except ProductNotFound:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")
    except Exception as e:
        raise ai_error_to_http(e)


@router.post("/products/{product_id}/description")
async def generate_description(
    product_id: int,
    tone: Tone = "friendly",
    regenerate: bool = False,
    admin: User = Depends(get_api_admin)
):
    """상품 설명 생성 (초안으로 저장)"""
    content_id, result = await run_ai(
        ProductDescriptionGenerator().generate(product_id, admin.id, tone, regenerate)
    )

    return {"content_id": content_id, "product_id": product_id, **asdict(result)}


class BatchRequest(BaseModel):
    product_ids: list[int] = Field(min_length=1, max_length=20)
    tone: Tone = "friendly"


@router.post("/products/description/batch")
async def generate_descriptions_batch(
    body: BatchRequest,
    background_tasks: BackgroundTasks,
    admin: User = Depends(get_api_admin)
):
    """배치 설명 생성"""
    generator = BatchDescriptionGenerator()

    if len(body.product_ids) > 10:
        # 10개 초과면 응답을 먼저 보내고 백그라운드에서 처리 (세션은 작업이 스스로 연다)
        background_tasks.add_task(generator.generate_batch, body.product_ids, admin.id, body.tone)
        return {"status": "processing", "count": len(body.product_ids)}

    results = await generator.generate_batch(body.product_ids, admin.id, body.tone)

    return {"generated": len(results), "content_ids": results}


@router.get("/products/{product_id}/description")
async def get_description(product_id: int):
    """저장된 설명 조회 (AI를 부르지 않음)"""
    found = find_content(product_id, ContentType.DESCRIPTION)
    if not found:
        raise HTTPException(status_code=404, detail="생성된 설명이 없습니다")

    content_id, data = found

    return {"content_id": content_id, "product_id": product_id, "content": data}
