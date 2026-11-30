from dataclasses import asdict, dataclass, field

from sqlmodel import Session, select

from app.database import engine
from app.models.content_generation import ContentTemplate, ContentType
from app.services.ai.guard import fill_template
from app.services.ai.utils import AIResponseError
from app.services.content_generation.common import (
    ask_json, find_content, load_product, need_text, product_block, save_content, text_list
)


@dataclass
class ProductDescription:
    """상품 설명 결과"""
    short_description: str  # 한 줄 요약 (50자)
    description: str        # 본문 (200-500자)
    highlights: list[str]   # 주요 특징 (3-5개)
    usage_scenarios: list[str] = field(default_factory=list)  # 사용 시나리오


DESCRIPTION_PROMPT = """다음 상품 정보를 바탕으로 매력적인 상품 설명을 작성하세요.

{product_info}

== 작성 규칙 ==
1. 고객의 니즈와 혜택 중심으로 작성
2. 스펙 나열보다 경험과 가치 강조
3. 자연스럽고 읽기 쉬운 문체
4. 과장된 표현 지양
5. 상품 정보에 없는 사실(성능 수치, 인증, 소재 등)은 지어내지 않기
{category_guide}
== 톤앤매너 ==
{tone_guide}

다음 키를 가진 JSON 객체 하나로 응답하세요.
- short_description: 50자 이내 한 줄 요약(문자열)
- description: 200-500자 본문 설명(문자열)
- highlights: 주요 특징 3-5개(문자열 배열)
- usage_scenarios: 사용 시나리오 2개(문자열 배열)
"""

TONE_GUIDES = {
    "friendly": "친근하고 따뜻한 톤. 고객과 대화하듯 편안하게.",
    "formal": "격식 있고 신뢰감 있는 톤. 전문적이고 객관적으로.",
    "casual": "캐주얼하고 젊은 톤. 트렌디하고 활기차게.",
    "luxury": "고급스럽고 세련된 톤. 품격과 가치를 강조."
}



# 카테고리 이름에 따라 프롬프트에 덧붙이는 작성 규칙
CATEGORY_GUIDES = {
    "패션": "패션 상품: 스타일링 제안, 계절·상황별 활용, 소재와 핏, 코디 아이템 추천을 포함하세요.",
    "전자제품": "전자제품: 기술 정보를 쉽게 풀고, 실제 사용 경험과 호환성·연결성 안내를 포함하세요.",
    "식품": "식품: 맛과 향의 묘사, 원산지·재료, 조리법과 활용법을 포함하세요. 건강 효능은 단정하지 마세요.",
    "뷰티": "뷰티 상품: 사용감과 사용 방법·순서, 피부 타입별 안내를 포함하세요. 효과는 단정하지 마세요."
}


class ProductDescriptionGenerator:
    """상품 설명 생성기"""

    async def generate(
        self,
        product_id: int,
        user_id: int,
        tone: str = "friendly",
        regenerate: bool = False
    ) -> tuple[int, ProductDescription]:
        """상품 설명 생성. (저장된 콘텐츠 번호, 설명)을 돌려줍니다."""

        # 같은 톤으로 만든 결과가 이미 있으면 AI를 부르지 않는다
        if not regenerate:
            found = find_content(product_id, ContentType.DESCRIPTION, tone=tone)
            if found:
                return found[0], ProductDescription(**found[1])

        info = load_product(product_id)
        template = self._get_template(info["category_id"])

        prompt = self._build_prompt(info, tone, template)
        data, response = await ask_json(
            prompt, user_id, max_tokens=1200,
            system_extra=template.system_prompt if template else ""
        )

        result = self._validate(data)  # 검사를 통과한 것만 저장한다
        content_id = save_content(
            product_id, ContentType.DESCRIPTION, "ko", asdict(result), response,
            extra={"tone": tone}
        )

        return content_id, result

    def _get_template(self, category_id: int | None) -> ContentTemplate | None:
        """카테고리별 템플릿, 없으면 기본(카테고리 없음) 템플릿"""
        with Session(engine) as session:
            for category in (category_id, None):
                template = session.exec(
                    select(ContentTemplate)
                    .where(
                        ContentTemplate.content_type == ContentType.DESCRIPTION,
                        ContentTemplate.category_id == category,
                        ContentTemplate.is_active == True
                    )
                ).first()
                if template:
                    return template

        return None

    def _build_prompt(self, info: dict, tone: str, template: ContentTemplate | None) -> str:
        """프롬프트 생성"""
        tone_guide = TONE_GUIDES.get(tone, TONE_GUIDES["friendly"])  # 요청한 톤이 우선합니다
        guide = CATEGORY_GUIDES.get(info["category"], "")
        values = {
            "product_info": product_block(info),
            "category_guide": guide + "\n" if guide else "",
            "tone_guide": tone_guide,
        }

        text = template.user_prompt_template if template else DESCRIPTION_PROMPT
        return fill_template(text, **values)

    def _validate(self, data: dict) -> ProductDescription:
        """AI 응답 검사. 필수 값이 없으면 AIResponseError"""
        highlights = text_list(data.get("highlights"), 5, 100)
        if not highlights:
            raise AIResponseError("응답에 highlights 값이 없습니다")

        return ProductDescription(
            short_description=need_text(data, "short_description", 100),
            description=need_text(data, "description", 1000),
            highlights=highlights,
            usage_scenarios=text_list(data.get("usage_scenarios"), 5, 100)
        )
