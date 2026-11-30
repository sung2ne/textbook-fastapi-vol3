import asyncio
import logging
from dataclasses import dataclass
from enum import Enum

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.database import engine
from app.models.content_generation import ContentType, TermTranslation
from app.services.ai.guard import clamp_number, fill_template, wrap_untrusted
from app.services.ai.utils import AIResponseError
from app.services.content_generation.common import (
    ask_json, find_content, load_product, need_text, save_content, text_list
)

logger = logging.getLogger(__name__)


class Language(str, Enum):
    """지원 언어"""
    KO = "ko"  # 한국어
    EN = "en"  # 영어
    JA = "ja"  # 일본어
    ZH_CN = "zh-CN"  # 중국어 간체
    ZH_TW = "zh-TW"  # 중국어 번체
    VI = "vi"  # 베트남어
    TH = "th"  # 태국어


LANGUAGE_NAMES = {
    Language.KO: "한국어",
    Language.EN: "영어",
    Language.JA: "일본어",
    Language.ZH_CN: "중국어(간체)",
    Language.ZH_TW: "중국어(번체)",
    Language.VI: "베트남어",
    Language.TH: "태국어"
}


TRANSLATION_PROMPT = """다음 글을 {source_name}에서 {target_name}로 번역하세요.

{text}

== 번역 규칙 ==
1. 자연스러운 {target_name} 표현을 씁니다.
2. 상품명의 브랜드명은 번역하지 않거나 음역합니다.
3. 금액과 단위는 환산하지 말고 원문 그대로 둡니다(예: "30,000원").
4. 문화적 뉘앙스를 고려하고, 전문 용어는 그 언어에서 통용되는 표현을 씁니다.
5. 원문에 없는 내용을 덧붙이지 않습니다.

번역문을 translation 키에 담은 JSON 객체 하나로 응답하세요.
"""

PRODUCT_TRANSLATION_PROMPT = """다음 상품 정보를 {source_name}에서 {target_name}로 번역하세요.

{text}

== 번역 규칙 ==
1. 자연스러운 {target_name} 표현을 씁니다.
2. 상품명의 브랜드명은 번역하지 않거나 음역합니다.
3. 금액과 단위는 환산하지 말고 원문 그대로 둡니다(예: "30,000원").
4. 원문에 없는 내용을 덧붙이지 않습니다.

다음 키를 가진 JSON 객체 하나로 응답하세요.
- name: 번역한 상품명(문자열)
- description: 번역한 설명(문자열, 원문에 설명이 없으면 빈 문자열)
"""


def token_budget(text: str) -> int:
    """번역문 길이에 맞춘 출력 한도. 너무 작으면 번역이 잘리고, 한도가 없으면 요금이 커집니다."""
    return min(max(512, len(text) * 4), 4000)


class TranslationService:
    """번역 서비스"""

    async def translate(
        self,
        text: str,
        target_lang: Language,
        user_id: int,
        source_lang: Language = Language.KO
    ) -> str:
        """텍스트 번역. 실패하면 빈 글을 돌려주지 않고 예외를 올립니다."""
        if source_lang == target_lang:
            return text

        prompt = fill_template(
            TRANSLATION_PROMPT,
            source_name=LANGUAGE_NAMES[source_lang],
            target_name=LANGUAGE_NAMES[target_lang],
            text=wrap_untrusted("원문", text)
        )

        data, _ = await ask_json(prompt, user_id, max_tokens=token_budget(text))

        return need_text(data, "translation", max(len(text) * 5, 500))

    async def translate_product(
        self,
        product_id: int,
        target_lang: Language,
        user_id: int,
        regenerate: bool = False
    ) -> tuple[int, dict]:
        """상품명과 설명 번역. (저장된 콘텐츠 번호, {"name", "description"})을 돌려줍니다."""

        # 이미 있는 번역(관리자가 고쳐 승인한 것 포함)이 있으면 그대로 돌려준다
        if not regenerate:
            found = find_content(product_id, ContentType.TRANSLATION, language=target_lang.value)
            if found:
                return found

        info = load_product(product_id)
        source = f"상품명: {info['name'][:100]}\n설명: {info['description'][:1000] or '없음'}"
        prompt = fill_template(
            PRODUCT_TRANSLATION_PROMPT,
            source_name=LANGUAGE_NAMES[Language.KO],
            target_name=LANGUAGE_NAMES[target_lang],
            text=wrap_untrusted("원문", source)
        )

        data, response = await ask_json(prompt, user_id, max_tokens=token_budget(source))

        translations = {
            "name": need_text(data, "name", 300),
            "description": (data.get("description") or "").strip()[:5000]
            if isinstance(data.get("description"), str) else ""
        }
        if info["description"] and not translations["description"]:
            raise AIResponseError("응답에 description 값이 없습니다")

        content_id = save_content(
            product_id, ContentType.TRANSLATION, target_lang.value, translations, response
        )

        return content_id, translations


class BatchTranslator:
    """배치 번역"""

    async def translate_products(
        self,
        product_ids: list[int],
        target_langs: list[Language],
        user_id: int
    ) -> dict[int, dict[str, dict]]:
        """여러 상품 번역. {상품 번호: {언어: {"name", "description"}}}, 실패한 조합은 빠집니다."""
        service = TranslationService()
        results: dict[int, dict[str, dict]] = {}

        semaphore = asyncio.Semaphore(3)  # 동시 요청 제한

        async def translate_one(pid: int, lang: Language):
            async with semaphore:
                try:
                    _, translation = await service.translate_product(pid, lang, user_id)
                    results.setdefault(pid, {})[lang.value] = translation
                except Exception as e:
                    logger.warning("상품 %s %s 번역 실패: %s", pid, lang.value, type(e).__name__)

        await asyncio.gather(*[
            translate_one(pid, lang)
            for pid in dict.fromkeys(product_ids)
            for lang in dict.fromkeys(target_langs)
        ])

        return results


QUALITY_PROMPT = """다음 번역을 평가하세요.

{original}

{translated}

평가 기준: 정확성(원문 의미가 정확한가), 자연스러움, 용어 일관성, 문화적 적절성.

다음 키를 가진 JSON 객체 하나로 응답하세요.
- score: 0.0에서 1.0 사이의 숫자(1.0이 가장 좋음)
- issues: 문제점(문자열 배열, 없으면 빈 배열)
"""


@dataclass
class QualityCheck:
    """품질 검증 결과"""
    score: float  # 0.0 ~ 1.0
    issues: list[str]
    is_acceptable: bool


class TranslationQualityChecker:
    """번역 품질 검증"""

    ACCEPT_SCORE = 0.7  # 이 책이 정한 합격선

    async def check(
        self,
        original: str,
        translated: str,
        target_lang: Language,
        user_id: int
    ) -> QualityCheck:
        """품질 검증. 판단하지 못하면 예외(AIResponseError 등)를 올립니다."""
        prompt = fill_template(
            QUALITY_PROMPT,
            original=wrap_untrusted(f"원문({LANGUAGE_NAMES[Language.KO]})", original[:2000]),
            translated=wrap_untrusted(f"번역문({LANGUAGE_NAMES[target_lang]})", translated[:4000])
        )

        data, _ = await ask_json(prompt, user_id, max_tokens=600, small=True)

        score = data.get("score")
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise AIResponseError("응답에 score 값이 없습니다")
        score = clamp_number(score, 0.0, 1.0)

        return QualityCheck(
            score=score,
            issues=text_list(data.get("issues"), 5, 200),
            is_acceptable=score >= self.ACCEPT_SCORE
        )

    async def check_product(
        self,
        product_id: int,
        target_lang: Language,
        user_id: int
    ) -> QualityCheck:
        """저장된 상품 번역(이름과 설명)을 검증. 둘 중 낮은 점수를 씁니다."""
        found = find_content(product_id, ContentType.TRANSLATION, language=target_lang.value)
        if not found:
            return QualityCheck(0.0, ["번역이 없습니다"], False)

        info = load_product(product_id)
        translations = found[1]

        pairs = [(info["name"], translations.get("name", ""))]
        if info["description"]:
            pairs.append((info["description"], translations.get("description", "")))

        checks = [await self.check(o, t, target_lang, user_id) for o, t in pairs]
        worst = min(checks, key=lambda c: c.score)

        return QualityCheck(
            score=worst.score,
            issues=[issue for c in checks for issue in c.issues],
            is_acceptable=all(c.is_acceptable for c in checks)
        )


class TranslationMemory:
    """번역 메모리 (용어집)"""

    async def get_or_translate(
        self,
        text: str,
        target_lang: Language,
        user_id: int,
        category: str = "general"
    ) -> str:
        """저장된 용어 번역이 있으면 쓰고, 없으면 번역해서 저장합니다."""
        text = text.strip()
        if not text or len(text) > 200:
            raise ValueError("용어는 1자 이상 200자 이하여야 합니다.")

        def lookup() -> str | None:
            with Session(engine) as session:
                row = session.exec(
                    select(TermTranslation).where(
                        TermTranslation.source_text == text,
                        TermTranslation.target_lang == target_lang.value,
                        TermTranslation.category == category
                    )
                ).first()
                return row.target_text if row else None

        existing = lookup()
        if existing:
            return existing

        translated = (await TranslationService().translate(text, target_lang, user_id))[:500]

        with Session(engine) as session:
            session.add(TermTranslation(
                source_text=text, source_lang="ko", target_text=translated,
                target_lang=target_lang.value, category=category
            ))
            try:
                session.commit()
            except IntegrityError:  # 동시에 같은 용어를 번역한 요청이 먼저 저장했다
                session.rollback()
                return lookup() or translated

        return translated

    async def translate_with_terms(
        self,
        text: str,
        target_lang: Language,
        user_id: int,
        terms: dict[str, str] | None = None
    ) -> str:
        """용어를 지정해 번역. 지정한 용어는 모델이 번역하지 않고 마지막에 끼워 넣습니다."""
        processed = text
        markers: dict[str, str] = {}

        for i, (ko_term, target_term) in enumerate((terms or {}).items()):
            marker = f"__TERM_{i}__"
            if ko_term in processed:
                processed = processed.replace(ko_term, marker)
                markers[marker] = target_term

        translated = await TranslationService().translate(processed, target_lang, user_id)

        # 표지가 모두 살아 있어야 복원할 수 있다
        if any(marker not in translated for marker in markers):
            raise AIResponseError("번역문에서 용어 표지가 사라졌습니다")

        for marker, term in markers.items():
            translated = translated.replace(marker, term)

        if "__TERM_" in translated:
            raise AIResponseError("복원되지 않은 용어 표지가 남았습니다")

        return translated
