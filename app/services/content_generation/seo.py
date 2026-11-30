from dataclasses import asdict, dataclass

from app.config import settings
from app.models.content_generation import ContentType
from app.services.ai.guard import fill_template
from app.services.content_generation.common import (
    ProductNotFound, ask_json, find_content, load_product, need_text, product_block,
    save_content, text_list
)
from sqlmodel import Session, func, select
from app.database import engine
from app.models import Category, Product
from app.services.ai.guard import wrap_untrusted
from app.services.ai.utils import AIResponseError


@dataclass
class SEOContent:
    """SEO 콘텐츠"""
    meta_title: str           # 약 60자 안팎(관례)
    meta_description: str     # 약 160자 안팎(관례)
    keywords: list[str]       # 본문·대체 텍스트에 쓸 단어 후보
    h1_title: str             # 페이지 제목
    alt_texts: list[str]      # 이미지 대체 텍스트


SEO_PROMPT = """다음 상품의 검색 엔진 최적화용 글을 작성하세요.

{product_info}

사이트명: {site_name}

== 작성 규칙 ==
1. Meta Title: 핵심 키워드를 앞쪽에 두고 사이트명을 포함합니다. 60자 안팎으로 짧게 씁니다.
2. Meta Description: 클릭하고 싶어지는 설명, 키워드는 자연스럽게. 160자 안팎으로 씁니다.
3. Keywords: 검색에 쓰일 만한 단어 5-10개, 구체적인 표현도 포함합니다.
4. H1 Title: 페이지 내용을 명확히 설명합니다.
5. Alt Text: 이미지 내용을 설명하는 문장 3개.
6. 상품 정보에 없는 사실은 쓰지 않습니다.

다음 키를 가진 JSON 객체 하나로 응답하세요.
- meta_title: 문자열
- meta_description: 문자열
- keywords: 문자열 배열
- h1_title: 문자열
- alt_texts: 문자열 배열
"""


class SEOContentGenerator:
    """SEO 콘텐츠 생성기"""

    async def generate(
        self,
        product_id: int,
        user_id: int,
        regenerate: bool = False
    ) -> tuple[int, SEOContent]:
        """SEO 콘텐츠 생성. (저장된 콘텐츠 번호, SEO 글)을 돌려줍니다."""

        if not regenerate:
            found = find_content(product_id, ContentType.SEO)
            if found:
                return found[0], SEOContent(**found[1])

        info = load_product(product_id)
        prompt = fill_template(
            SEO_PROMPT,
            product_info=product_block(info),
            site_name=settings.SITE_NAME
        )

        # 짧은 구조화 출력이라 저가 모델(small=True)로 충분하고, 어차피 사람이 검수한다
        data, response = await ask_json(prompt, user_id, max_tokens=1000, small=True)

        result = SEOContent(
            meta_title=need_text(data, "meta_title", 100),
            meta_description=need_text(data, "meta_description", 300),
            keywords=text_list(data.get("keywords"), 10, 30),
            h1_title=need_text(data, "h1_title", 100),
            alt_texts=text_list(data.get("alt_texts"), 5, 100)
        )

        content_id = save_content(product_id, ContentType.SEO, "ko", asdict(result), response)

        return content_id, result


KEYWORD_PROMPT = """다음 상품에 어울리는 검색 키워드 후보를 제안하세요. 실제 검색량은 알 수 없으므로 추정하지 마세요.

{product_info}

다음 키를 가진 JSON 객체 하나로 응답하세요. 각 값은 문자열 배열이고 키마다 3-5개를 제안합니다.
- primary_keywords: 핵심 키워드
- secondary_keywords: 보조 키워드
- long_tail_keywords: 구체적인 긴 키워드
- question_keywords: 질문형 키워드(어떻게, 추천 등)
- related_keywords: 연관 키워드
"""


class KeywordResearcher:
    """키워드 후보 제안"""

    KEYS = (
        "primary_keywords", "secondary_keywords", "long_tail_keywords",
        "question_keywords", "related_keywords"
    )

    async def research(self, product_id: int, user_id: int) -> dict[str, list[str]]:
        """키워드 후보 제안. 응답에 하나도 없으면 실패로 봅니다."""
        info = load_product(product_id)
        prompt = fill_template(KEYWORD_PROMPT, product_info=product_block(info))

        data, _ = await ask_json(prompt, user_id, max_tokens=800, small=True)

        result = {key: text_list(data.get(key), 5, 30) for key in self.KEYS}
        if not any(result.values()):
            raise AIResponseError("응답에 키워드가 없습니다")

        return result


CATEGORY_SEO_PROMPT = """다음 카테고리 페이지의 SEO 글을 작성하세요.

{category_info}
상품 수: {product_count}개
사이트명: {site_name}

다음 키를 가진 JSON 객체 하나로 응답하세요.
- meta_title: 60자 안팎(문자열)
- meta_description: 160자 안팎(문자열)
- h1_title: 문자열
- intro_text: 100-200자 카테고리 소개(문자열)
- faq: 사용자가 궁금해할 질문과 답변 3개(question, answer 키를 가진 객체 배열)
"""


@dataclass
class CategorySEO:
    """카테고리 SEO"""
    meta_title: str
    meta_description: str
    h1_title: str
    intro_text: str       # 카테고리 소개 텍스트
    faq: list[dict]       # FAQ 섹션


class CategorySEOGenerator:
    """카테고리 SEO 생성기"""

    async def generate(self, category_id: int, user_id: int) -> CategorySEO:
        """카테고리 SEO 생성"""
        with Session(engine) as session:
            category = session.get(Category, category_id)
            if not category or not category.is_active:
                raise ProductNotFound(f"카테고리를 찾을 수 없습니다: {category_id}")

            name = category.name
            count = session.exec(
                select(func.count(Product.id))
                .where(Product.category_id == category_id, Product.is_active == True)
            ).one()

        prompt = fill_template(
            CATEGORY_SEO_PROMPT,
            category_info=wrap_untrusted("카테고리", f"이름: {name}"),
            product_count=str(count),
            site_name=settings.SITE_NAME
        )

        data, _ = await ask_json(prompt, user_id, max_tokens=1200, small=True)

        faq = [
            {"question": item["question"].strip()[:200], "answer": item["answer"].strip()[:500]}
            for item in (data.get("faq") if isinstance(data.get("faq"), list) else [])
            if isinstance(item, dict)
            and isinstance(item.get("question"), str) and isinstance(item.get("answer"), str)
        ][:5]

        return CategorySEO(
            meta_title=need_text(data, "meta_title", 100),
            meta_description=need_text(data, "meta_description", 300),
            h1_title=need_text(data, "h1_title", 100),
            intro_text=need_text(data, "intro_text", 500),
            faq=faq
        )


# 이 책이 정한 점검 기준(관례). Google의 규칙이 아닙니다.
TITLE_GUIDE = 60
DESCRIPTION_GUIDE = 160


@dataclass
class SEOScore:
    """SEO 점수"""
    overall: int           # 전체 점수 (0-100)
    title_score: int
    description_score: int
    keyword_score: int
    issues: list[str]      # 개선 필요 사항
    recommendations: list[str]


class SEOAnalyzer:
    """SEO 점검기"""

    def analyze(self, product_id: int) -> SEOScore:
        """저장된 SEO 글을 점검합니다. 없으면 0점."""
        name = load_product(product_id)["name"]  # 없는 상품이면 ProductNotFound

        found = find_content(product_id, ContentType.SEO)
        if not found:
            return SEOScore(0, 0, 0, 0, ["SEO 콘텐츠가 없습니다"], ["SEO 콘텐츠를 생성하세요"])

        data = found[1]
        issues: list[str] = []
        tips: list[str] = []

        title = data.get("meta_title", "")
        title_score = 100
        if len(title) > TITLE_GUIDE:
            title_score -= 20
            issues.append(f"제목이 관례(약 {TITLE_GUIDE}자)보다 깁니다 ({len(title)}자)")
            tips.append("한글은 글자 폭이 넓어 검색 결과에서 더 일찍 잘릴 수 있습니다")
        if name.lower() not in title.lower():
            title_score -= 15
            issues.append("제목에 상품명이 없습니다")

        description = data.get("meta_description", "")
        desc_score = 100
        if len(description) > DESCRIPTION_GUIDE:
            desc_score -= 20
            issues.append(f"설명이 관례(약 {DESCRIPTION_GUIDE}자)보다 깁니다 ({len(description)}자)")
        if len(description) < 50:
            desc_score -= 15
            issues.append("설명이 너무 짧습니다")
            tips.append("상품이 어떤 것인지 한두 문장으로 알려 주세요")

        keywords = data.get("keywords", [])
        keyword_score = 100
        if len(keywords) < 3:
            keyword_score -= 30
            issues.append("키워드 후보가 부족합니다")
            tips.append("본문과 이미지 설명에 쓸 단어를 더 정하세요")

        overall = (title_score + desc_score + keyword_score) // 3

        return SEOScore(overall, title_score, desc_score, keyword_score, issues, tips)
