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
from fastapi import Query
from app.services.content_generation.marketing import (
    ABTestCopyGenerator, MarketingChannel, MarketingCopyGenerator,
    MultiChannelGenerator, SeasonalCopyGenerator
)
from app.services.content_generation.seo import (
    CategorySEOGenerator, KeywordResearcher, SEOAnalyzer, SEOContentGenerator
)
from app.services.content_generation.seo_meta import json_ld_for
from app.services.content_generation.translation import (
    BatchTranslator, Language, TranslationQualityChecker, TranslationService
)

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


@router.post("/products/{product_id}/marketing")
async def generate_marketing_copy(
    product_id: int,
    channel: MarketingChannel,
    promotion: str | None = Query(default=None, max_length=200),
    target_audience: str = Query(default="2030 직장인", max_length=50),
    admin: User = Depends(get_api_admin)
):
    """마케팅 문구 생성"""
    content_id, copy = await run_ai(
        MarketingCopyGenerator().generate(product_id, channel, admin.id, promotion, target_audience)
    )

    return {"content_id": content_id, "product_id": product_id, **copy.to_dict()}


@router.post("/products/{product_id}/marketing/all-channels")
async def generate_all_marketing_copies(
    product_id: int,
    promotion: str | None = Query(default=None, max_length=200),
    admin: User = Depends(get_api_admin)
):
    """전 채널 문구 생성"""
    results, failed = await run_ai(
        MultiChannelGenerator().generate_all_channels(product_id, admin.id, promotion=promotion)
    )

    return {
        "product_id": product_id,
        "copies": {ch.value: copy.to_dict() for ch, copy in results.items()},
        "failed": failed
    }


@router.post("/products/{product_id}/marketing/ab-test")
async def generate_ab_test_copies(
    product_id: int,
    channel: MarketingChannel,
    num_variations: int = Query(default=3, ge=1, le=4),
    admin: User = Depends(get_api_admin)
):
    """A/B 테스트 문구 생성"""
    variations = await run_ai(
        ABTestCopyGenerator().generate_variations(product_id, channel, admin.id, num_variations)
    )

    return {
        "product_id": product_id,
        "channel": channel.value,
        "variations": [
            {"content_id": cid, "style": style, **copy.to_dict()}
            for cid, style, copy in variations
        ]
    }


@router.post("/products/{product_id}/marketing/seasonal")
async def generate_seasonal_copy(
    product_id: int,
    channel: MarketingChannel,
    season: str = Query(min_length=1, max_length=50),
    discount_rate: int | None = Query(default=None, ge=1, le=90),
    admin: User = Depends(get_api_admin)
):
    """시즌·이벤트 문구 생성"""
    content_id, copy = await run_ai(
        SeasonalCopyGenerator().generate(product_id, channel, admin.id, season, discount_rate)
    )

    return {"content_id": content_id, "product_id": product_id, **copy.to_dict()}


@router.post("/products/{product_id}/seo")
async def generate_seo(
    product_id: int,
    regenerate: bool = False,
    admin: User = Depends(get_api_admin)
):
    """SEO 콘텐츠 생성"""
    content_id, result = await run_ai(
        SEOContentGenerator().generate(product_id, admin.id, regenerate)
    )

    return {
        "content_id": content_id,
        "product_id": product_id,
        **asdict(result),
        "structured_data": json_ld_for(product_id)  # 저장하지 않고 지금 상품 정보로 계산
    }


@router.post("/products/{product_id}/seo/keywords")
async def research_keywords(product_id: int, admin: User = Depends(get_api_admin)):
    """키워드 후보 제안"""
    result = await run_ai(KeywordResearcher().research(product_id, admin.id))

    return {"product_id": product_id, "keywords": result}


@router.get("/products/{product_id}/seo/score")
async def get_seo_score(product_id: int):
    """SEO 점검 (AI를 부르지 않음)"""
    try:
        score = SEOAnalyzer().analyze(product_id)
    except ProductNotFound:
        raise HTTPException(status_code=404, detail="상품을 찾을 수 없습니다")

    return {
        "product_id": product_id,
        "overall_score": score.overall,
        "title_score": score.title_score,
        "description_score": score.description_score,
        "keyword_score": score.keyword_score,
        "issues": score.issues,
        "recommendations": score.recommendations
    }


@router.post("/categories/{category_id}/seo")
async def generate_category_seo(category_id: int, admin: User = Depends(get_api_admin)):
    """카테고리 SEO 생성"""
    result = await run_ai(CategorySEOGenerator().generate(category_id, admin.id))

    return {"category_id": category_id, **asdict(result)}


class TranslateRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    target_lang: Language
    source_lang: Language = Language.KO


@router.post("/translate")
async def translate_text(body: TranslateRequest, admin: User = Depends(get_api_admin)):
    """텍스트 번역"""
    translated = await run_ai(
        TranslationService().translate(body.text, body.target_lang, admin.id, body.source_lang)
    )

    return {
        "original": body.text,
        "translated": translated,
        "source_lang": body.source_lang.value,
        "target_lang": body.target_lang.value
    }


@router.post("/products/{product_id}/translate")
async def translate_product(
    product_id: int,
    target_lang: Language,
    regenerate: bool = False,
    admin: User = Depends(get_api_admin)
):
    """상품 번역 (초안으로 저장)"""
    content_id, result = await run_ai(
        TranslationService().translate_product(product_id, target_lang, admin.id, regenerate)
    )

    return {
        "content_id": content_id,
        "product_id": product_id,
        "language": target_lang.value,
        "translations": result
    }


class LanguagesRequest(BaseModel):
    languages: list[Language] = Field(
        default_factory=lambda: [Language.EN, Language.JA, Language.ZH_CN],
        min_length=1, max_length=6
    )


@router.post("/products/{product_id}/translate/all")
async def translate_product_all_languages(
    product_id: int,
    body: LanguagesRequest | None = None,
    admin: User = Depends(get_api_admin)
):
    """상품 여러 언어 번역"""
    languages = (body or LanguagesRequest()).languages

    results = await run_ai(
        BatchTranslator().translate_products([product_id], languages, admin.id)
    )

    return {"product_id": product_id, "translations": results.get(product_id, {})}


@router.post("/products/{product_id}/translate/check")
async def check_translation_quality(
    product_id: int,
    target_lang: Language,
    admin: User = Depends(get_api_admin)
):
    """번역 품질 검증 (판단하지 못하면 502)"""
    result = await run_ai(
        TranslationQualityChecker().check_product(product_id, target_lang, admin.id)
    )

    return {
        "product_id": product_id,
        "language": target_lang.value,
        "score": result.score,
        "issues": result.issues,
        "is_acceptable": result.is_acceptable
    }
