from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import Session, col, select

from app.database import get_session
from app.models import Product, User
from app.routers.notification import get_api_user
from app.services.ai import ai_service
from app.services.ai.guard import (
    UNTRUSTED_RULE, enforce_user_quota, extract_json, fill_template, limit_input, wrap_untrusted
)
from app.services.ai.http_errors import ai_error_to_http
from sqlalchemy.orm import selectinload

router = APIRouter(prefix="/api/search", tags=["search"])


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=100)
    limit: int = Field(default=10, ge=1, le=20)


def find_products(session: Session, words: list[str], limit: int) -> list[dict]:
    """키워드가 이름에 들어 있는 판매 중 상품. 이미지는 한 번에 읽어 옵니다(N+1 방지)."""
    found: dict[int, dict] = {}

    for word in words:
        rows = session.exec(
            select(Product)
            .where(Product.is_active == True, col(Product.name).contains(word, autoescape=True))
            .options(selectinload(Product.images))
            .limit(limit)
        ).all()

        for p in rows:
            found.setdefault(p.id, {
                "id": p.id,
                "slug": p.slug,
                "name": p.name,
                "price": p.price,
                "image": p.main_image,
                "match_reason": f"'{word}' 포함"
            })

    return list(found.values())[:limit]


@router.post("/basic")
async def basic_search(body: SearchRequest, session: Session = Depends(get_session)):
    """기본 키워드 검색 (AI를 부르지 않음)"""
    return {"products": find_products(session, [body.query.strip()], body.limit)}


SEARCH_SYSTEM = (
    "당신은 쇼핑몰 검색어를 분석하는 도우미입니다. JSON 객체 하나로만 답하고 코드 블록으로 감싸지 마세요.\n"
    + UNTRUSTED_RULE
)

SEARCH_PROMPT = """고객의 검색어를 분석해, 상품 이름에 들어 있을 만한 짧은 키워드를 뽑으세요.

{query}

다음 키를 가진 JSON 객체 하나로 응답하세요.
- keywords: 상품 이름에서 찾을 키워드(문자열 배열, 1-3개, 각 20자 이내)
- analysis: 검색 의도를 한 줄로 요약(문자열, 50자 이내)
"""


@router.post("/ai")
async def ai_search(
    body: SearchRequest,
    session: Session = Depends(get_session),
    user: User = Depends(get_api_user)
):
    """AI 검색: 로그인 -> 길이 -> 하루 횟수 -> 분석(캐시) -> 키워드로 검색"""
    try:
        query = limit_input(body.query)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    try:
        await enforce_user_quota(user.id)
        response = await ai_service.chat_with_cache(
            [{"role": "user", "content": fill_template(SEARCH_PROMPT, query=wrap_untrusted("검색어", query))}],
            system=SEARCH_SYSTEM,
            small=True,
            max_tokens=500,
            use_cache=True  # 검색어만의 함수라 사용자끼리 공유해도 안전합니다
        )
    except Exception as e:
        raise ai_error_to_http(e)

    # 모델 응답은 믿지 않고 검사한다. 쓸 수 없으면 검색어 그대로 찾는다.
    data = extract_json(response.content)
    keywords, analysis = [], ""
    if isinstance(data, dict):
        raw = data.get("keywords")
        if isinstance(raw, list):
            keywords = [k.strip()[:20] for k in raw if isinstance(k, str) and k.strip()][:3]
        if isinstance(data.get("analysis"), str):
            analysis = data["analysis"].strip()[:100]

    return {
        "products": find_products(session, keywords or [query], body.limit),
        "analysis": analysis
    }
