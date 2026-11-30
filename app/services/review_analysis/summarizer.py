from dataclasses import dataclass

from sqlmodel import Session, select

from app.database import engine
from app.models import Product, Review
from app.services.ai import ai_service
from app.services.ai.guard import UNTRUSTED_RULE, extract_json, fill_template, wrap_untrusted
from app.services.ai.utils import AIResponseError
import json
import logging
from app.redis import get_redis

SYSTEM_PROMPT = "당신은 상품 리뷰를 요약하는 도우미입니다.\n" + UNTRUSTED_RULE


@dataclass
class ReviewSummary:
    """리뷰 요약 결과"""
    summary: str
    pros: list[str]  # 장점
    cons: list[str]  # 단점
    highlights: list[str]  # 주요 언급
    recommendation: str  # 추천 문구


SUMMARY_PROMPT = """다음은 상품에 대한 고객 리뷰들입니다.

{material}

위 리뷰들을 분석하여 요약해주세요.

JSON 객체만 출력하세요. 코드 블록으로 감싸거나 다른 설명을 붙이지 마세요.
{"summary": "전체 요약 (3-4문장)", "pros": ["장점1", "장점2", "장점3"], "cons": ["단점1", "단점2"], "highlights": ["주요 언급 사항"], "recommendation": "이 상품을 추천하는 또는 추천하지 않는 이유 한 문장"}

규칙:
1. 실제 리뷰 내용을 바탕으로 작성
2. 구체적인 키워드 포함 (빠른 배송, 좋은 품질 등)
3. 장단점을 균형있게 제시
4. 과장하지 말고 객관적으로 작성
"""


def str_list(value, limit: int = 5, max_len: int = 100) -> list[str]:
    """모델이 준 목록에서 문자열만, 개수와 길이를 제한해 남깁니다."""
    if not isinstance(value, list):
        return []

    return [v.strip()[:max_len] for v in value if isinstance(v, str) and v.strip()][:limit]


class ReviewSummarizer:
    """리뷰 요약기"""

    async def summarize_product(
        self,
        product_id: int,
        max_reviews: int = 50
    ) -> ReviewSummary:
        """상품 리뷰 요약. 호출하는 쪽이 상품 존재를 먼저 확인합니다."""

        # 상품 이름과 리뷰를 읽을 때만 세션을 열고, AI를 기다리는 동안은 닫아 둡니다
        with Session(engine) as session:
            product = session.get(Product, product_id)
            name = product.name if product else ""
            reviews = self._get_diverse_reviews(session, product_id, max_reviews)
            review_texts = self._format_reviews(reviews)

        if not reviews:
            return ReviewSummary(
                summary="아직 리뷰가 없습니다.",
                pros=[],
                cons=[],
                highlights=[],
                recommendation=""
            )

        # AI 요약
        return await self._generate_summary(name, len(reviews), review_texts)

    def _get_diverse_reviews(
        self,
        session: Session,
        product_id: int,
        max_reviews: int
    ) -> list[Review]:
        """평점별로 골고루 고릅니다. 의심 리뷰로 표시된 것은 뺍니다."""
        per_rating = max(max_reviews // 5, 1)
        all_reviews = []

        for rating in [5, 4, 3, 2, 1]:
            reviews = session.exec(
                select(Review)
                .where(
                    Review.product_id == product_id,
                    Review.rating == rating,
                    Review.is_flagged == False
                )
                .order_by(Review.created_at.desc())
                .limit(per_rating)
            ).all()
            all_reviews.extend(reviews)

        return all_reviews

    def _format_reviews(self, reviews: list[Review]) -> str:
        """리뷰 포맷팅"""
        lines = []

        for r in reviews:
            rating = min(max(r.rating, 1), 5)
            stars = "★" * rating + "☆" * (5 - rating)
            lines.append(f"[{stars}] {r.content[:200]}")

        return "\n".join(lines)

    async def _generate_summary(
        self,
        product_name: str,
        review_count: int,
        reviews_text: str
    ) -> ReviewSummary:
        """AI 요약 생성. 상품 이름도 판매자가 쓴 글이므로 리뷰와 같은 구간에 넣습니다."""
        material = wrap_untrusted(
            "상품과 리뷰",
            f"상품명: {product_name[:100]}\n리뷰 수: {review_count}개\n\n{reviews_text}"
        )
        prompt = fill_template(SUMMARY_PROMPT, material=material)

        response = await ai_service.chat(
            messages=[{"role": "user", "content": prompt}],
            system=SYSTEM_PROMPT,
            small=True,
            max_tokens=800
        )

        return self._parse_summary(response.content)

    def _parse_summary(self, content: str) -> ReviewSummary:
        """AI 응답 파싱과 검사. 형식이 틀리면 응답 일부를 그대로 쓰지 않고 예외를 올립니다."""
        data = extract_json(content, "{")
        summary = data.get("summary") if isinstance(data, dict) else None

        if not isinstance(summary, str) or not summary.strip():
            raise AIResponseError("리뷰 요약 응답의 형식이 올바르지 않습니다.")

        recommendation = data.get("recommendation")

        return ReviewSummary(
            summary=summary.strip()[:600],
            pros=str_list(data.get("pros")),
            cons=str_list(data.get("cons")),
            highlights=str_list(data.get("highlights")),
            recommendation=recommendation.strip()[:200] if isinstance(recommendation, str) else ""
        )


class RatingBasedSummarizer:
    """평점별 요약"""

    def _reviews_by_rating(self, product_id: int) -> dict[int, list[str]]:
        """평점별 리뷰 본문을 읽어 옵니다. 세션은 읽는 동안만 엽니다."""
        with Session(engine) as session:
            return {
                rating: [
                    r.content[:100] for r in session.exec(
                        select(Review)
                        .where(
                            Review.product_id == product_id,
                            Review.rating == rating,
                            Review.is_flagged == False
                        )
                        .limit(20)
                    ).all()
                ]
                for rating in [5, 4, 3, 2, 1]
            }

    async def summarize_by_rating(self, product_id: int) -> dict[int, str]:
        """평점별 요약"""
        summaries = {}

        for rating, contents in self._reviews_by_rating(product_id).items():
            if not contents:
                summaries[rating] = "해당 평점의 리뷰가 없습니다."
                continue

            prompt = (
                f"다음은 {rating}점 리뷰들입니다.\n\n"
                + wrap_untrusted("리뷰", "\n".join(contents))
                + f"\n\n왜 고객들이 {rating}점을 주었는지 2문장으로 요약하세요."
            )

            response = await ai_service.chat(
                messages=[{"role": "user", "content": prompt}],
                system=SYSTEM_PROMPT,
                small=True,
                max_tokens=300
            )

            summaries[rating] = response.content.strip()[:300]

        return summaries


logger = logging.getLogger(__name__)

REPRESENTATIVE_TTL = 6 * 3600
REPRESENTATIVE_MAX = 5  # AI는 5개를 골라 저장하고, 조회할 때 요청한 수만큼 잘라 씁니다


def mask_name(name: str | None) -> str:
    """이름의 첫 글자만 남깁니다. 홍길동 -> 홍**"""
    if not name:
        return "익명"

    return name[0] + "*" * (len(name) - 1)


class RepresentativeReviewSelector:
    """대표 리뷰 선택"""

    def _load_reviews(self, product_id: int) -> list[dict]:
        """도움됨 순으로 20개. 세션 밖에서 쓸 수 있게 값만 복사합니다."""
        with Session(engine) as session:
            reviews = session.exec(
                select(Review)
                .where(Review.product_id == product_id, Review.is_flagged == False)
                .order_by(Review.helpful_count.desc(), Review.id)
                .limit(20)
            ).all()

            return [
                {
                    "id": r.id,
                    "content": r.content,
                    "rating": r.rating,
                    "user_name": mask_name(r.user.name if r.user else None)
                }
                for r in reviews
            ]

    @staticmethod
    def _key(product_id: int) -> str:
        return f"review:representative:{product_id}"

    async def get(self, product_id: int, count: int = 3) -> list[dict]:
        """조회용. AI를 부르지 않습니다. 저장된 선택이 있으면 그것을, 없으면 도움됨 순 상위를 돌려줍니다."""
        redis = await get_redis()

        cached = await redis.get(self._key(product_id))
        if cached is not None:
            return json.loads(cached)[:count]

        return self._load_reviews(product_id)[:count]

    async def refresh(self, product_id: int, force: bool = False) -> bool:
        """AI로 대표 리뷰를 골라 저장합니다(백그라운드 작업용). 골랐으면 True."""
        redis = await get_redis()
        key = self._key(product_id)

        if not force and await redis.exists(key):
            return False

        # 같은 상품을 동시에 고르지 않도록 잠급니다. 잠금은 30초 뒤 저절로 풀립니다.
        if not await redis.set(f"{key}:lock", 1, nx=True, ex=30):
            return False

        try:
            reviews = self._load_reviews(product_id)
            if len(reviews) <= REPRESENTATIVE_MAX:
                return False  # 고를 것이 없습니다. 조회가 도움됨 순으로 답합니다.

            picked = await self._pick_by_ai(reviews, REPRESENTATIVE_MAX)
            if not picked:
                return False

            await redis.set(key, json.dumps(picked, ensure_ascii=False), ex=REPRESENTATIVE_TTL)
            return True
        except Exception as e:
            logger.error("대표 리뷰 선택 실패: %s", type(e).__name__)
            return False
        finally:
            await redis.delete(f"{key}:lock")

    async def invalidate(self, product_id: int):
        """저장된 선택을 지웁니다. 리뷰가 표시·해제되면 대표 리뷰도 다시 골라야 합니다."""
        redis = await get_redis()
        await redis.delete(self._key(product_id))

    async def _pick_by_ai(self, reviews: list[dict], count: int) -> list[dict]:
        """AI로 대표 리뷰를 고릅니다. 유효한 번호가 없으면 빈 목록."""
        listing = "\n".join(f"[{i}] {r['content'][:150]}" for i, r in enumerate(reviews))
        prompt = (
            f"다음 리뷰들 중 가장 대표적인 리뷰 {count}개를 선택하세요.\n\n"
            + wrap_untrusted("리뷰 목록", listing)
            + "\n\n선택 기준:\n1. 상품의 특징을 잘 설명\n2. 구체적이고 도움이 됨\n"
            "3. 긍정/부정 균형있게 선택\n\n"
            'JSON 객체만 출력하세요. 코드 블록으로 감싸지 마세요. 예: {"selected": [0, 3, 5]}'
        )

        response = await ai_service.chat(
            messages=[{"role": "user", "content": prompt}],
            system=SYSTEM_PROMPT,
            small=True,
            max_tokens=300
        )

        data = extract_json(response.content, "{")
        selected = data.get("selected") if isinstance(data, dict) else None
        if not isinstance(selected, list):
            return []

        indices = []
        for i in selected:
            valid = isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(reviews)
            if valid and i not in indices:
                indices.append(i)

        return [reviews[i] for i in indices[:count]]
