import json
import logging

from sqlmodel import Session, col, select

from app.database import engine
from app.models import Category, Product
from app.models.content_generation import ContentStatus, ContentType, GeneratedContent
from app.services.ai import ai_service
from app.services.ai.guard import UNTRUSTED_RULE, enforce_user_quota, extract_json, wrap_untrusted
from app.services.ai.utils import AIResponseError

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = (
    "당신은 쇼핑몰의 콘텐츠 작성자입니다. 요청한 키를 가진 JSON 객체 하나로만 답하세요. "
    "코드 블록으로 감싸지 마세요.\n" + UNTRUSTED_RULE
)


class ProductNotFound(ValueError):
    """없는 상품이거나 판매를 중단한 상품"""


def load_product(product_id: int) -> dict:
    """상품 정보를 읽어 평범한 딕셔너리로 돌려줍니다. 세션은 바로 닫습니다."""
    with Session(engine) as session:
        product = session.get(Product, product_id)
        if not product or not product.is_active:
            raise ProductNotFound(f"상품을 찾을 수 없습니다: {product_id}")

        category = session.get(Category, product.category_id) if product.category_id else None

        return {
            "id": product.id,
            "name": product.name,
            "price": product.price,
            "description": product.description or "",
            "category_id": product.category_id,
            "category": category.name if category else "기타",
        }


def product_block(info: dict) -> str:
    """프롬프트에 넣을 상품 정보. 사람이 입력한 글이므로 구분 기호로 감쌉니다."""
    text = (
        f"이름: {info['name'][:100]}\n"
        f"카테고리: {info['category']}\n"
        f"가격: {info['price']:,}원\n"
        f"설명: {(info['description'] or '없음')[:1000]}"
    )

    return wrap_untrusted("상품 정보", text)


async def ask_json(
    prompt: str,
    user_id: int,
    max_tokens: int = 800,
    small: bool = False,
    system_extra: str = ""
):
    """횟수를 세고 AI를 불러 JSON 객체를 읽습니다. (딕셔너리, AIResponse)를 돌려줍니다."""
    await enforce_user_quota(user_id)  # AI를 부르기 직전에 센다

    response = await ai_service.chat(
        [{"role": "user", "content": prompt}],
        system=(SYSTEM_PROMPT + "\n" + system_extra).strip(),
        small=small,
        max_tokens=max_tokens
    )

    data = extract_json(response.content)
    if not isinstance(data, dict):
        raise AIResponseError("응답이 JSON 객체가 아닙니다")

    return data, response


def need_text(data: dict, key: str, max_len: int) -> str:
    """필수 문자열 필드. 없거나 비었으면 실패로 봅니다. 너무 길면 자릅니다."""
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise AIResponseError(f"응답에 {key} 값이 없습니다")

    return value.strip()[:max_len]


def text_list(value, limit: int, max_len: int) -> list[str]:
    """문자열 목록 필드. 문자열이 아닌 항목은 버립니다."""
    if not isinstance(value, list):
        return []

    return [v.strip()[:max_len] for v in value if isinstance(v, str) and v.strip()][:limit]


def save_content(
    product_id: int,
    content_type: ContentType,
    language: str,
    data: dict,
    response,
    extra: dict | None = None
) -> int:
    """검증을 통과한 결과만 초안으로 저장합니다. 모델 이름과 토큰은 실제 응답에서 가져옵니다."""
    with Session(engine) as session:
        row = GeneratedContent(
            product_id=product_id,
            content_type=content_type,
            language=language,
            content=json.dumps(data, ensure_ascii=False),
            extra=extra or {},
            provider=response.provider,
            model=response.model,
            prompt_tokens=response.usage.get("input_tokens", 0),
            completion_tokens=response.usage.get("output_tokens", 0),
        )
        session.add(row)
        session.commit()
        session.refresh(row)

        return row.id


def find_content(
    product_id: int,
    content_type: ContentType,
    language: str = "ko",
    **match
) -> tuple[int, dict] | None:
    """저장해 둔 가장 최근 결과. match로 extra의 값(톤·채널 등)이 같은 것만 찾습니다."""
    with Session(engine) as session:
        rows = session.exec(
            select(GeneratedContent)
            .where(
                GeneratedContent.product_id == product_id,
                GeneratedContent.content_type == content_type,
                GeneratedContent.language == language,
                col(GeneratedContent.status).not_in([ContentStatus.ARCHIVED, ContentStatus.REJECTED])
            )
            .order_by(col(GeneratedContent.created_at).desc())
            .limit(20)
        ).all()

        for row in rows:
            if all(row.extra.get(k) == v for k, v in match.items()):
                return row.id, json.loads(row.content)

    return None
