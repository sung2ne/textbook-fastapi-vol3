import logging
import re
from collections import Counter
from dataclasses import dataclass

from app.services.ai import ai_service
from app.services.ai.guard import UNTRUSTED_RULE, extract_json, fill_template, wrap_untrusted
from app.services.review_analysis.sentiment import SENTIMENTS
from datetime import datetime, timedelta
from sqlmodel import Session, select
from app.models import Product, Review, ReviewAnalysis

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = "당신은 상품 리뷰에서 키워드를 뽑는 도우미입니다.\n" + UNTRUSTED_RULE


@dataclass
class Keyword:
    """추출된 키워드"""
    word: str
    count: int = 1
    sentiment: str = "neutral"  # positive, negative, neutral
    context: str = ""  # 원문 문맥


KEYWORD_PROMPT = """다음 리뷰에서 중요한 키워드를 추출하세요.

{review}

JSON 객체만 출력하세요. 코드 블록으로 감싸거나 다른 설명을 붙이지 마세요.
{"keywords": [{"word": "키워드", "sentiment": "positive, negative, neutral 중 하나", "context": "키워드가 포함된 원문 일부"}]}

규칙:
1. 상품 관련 키워드만 추출 (배송, 품질, 가격, 디자인 등)
2. 의미 없는 단어 제외 (이, 가, 를, 등)
3. 최대 5개까지 추출
"""


class KeywordExtractor:
    """키워드 추출기"""

    # 불용어: 아래 패턴이 두 글자 이상만 뽑으므로 한 글자 항목은 넣지 않습니다
    STOPWORDS = {
        "그냥", "정말", "너무", "아주", "매우", "진짜", "완전", "조금", "약간"
    }

    async def extract(self, review_text: str) -> list[Keyword]:
        """키워드 추출. AI가 실패하거나 하나도 못 뽑으면 정규식 추출로 대신합니다."""
        try:
            ai_keywords = await self._extract_by_ai(review_text)
        except Exception as e:
            # 키워드는 보조 정보이므로 실패해도 감정 분석 결과까지 버리지 않습니다
            logger.error("키워드 추출 실패: %s", type(e).__name__)
            ai_keywords = []

        if ai_keywords:
            return ai_keywords

        return self._extract_by_pattern(review_text)

    def _extract_by_pattern(self, text: str) -> list[Keyword]:
        """정규식 기반 간이 추출. 형태소 분석이 아닙니다."""
        # 한글 두 글자 이상의 덩어리를 그대로 뽑습니다
        words = re.findall(r"[가-힣]{2,}", text)

        # 불용어 제거
        filtered = [w for w in words if w not in self.STOPWORDS]

        # 빈도 계산
        counter = Counter(filtered)

        return [
            Keyword(word=word, count=count)
            for word, count in counter.most_common(10)
        ]

    async def _extract_by_ai(self, text: str) -> list[Keyword]:
        """AI 기반 추출"""
        prompt = fill_template(KEYWORD_PROMPT, review=wrap_untrusted("리뷰", text))

        response = await ai_service.chat(
            messages=[{"role": "user", "content": prompt}],
            system=SYSTEM_PROMPT,
            small=True,
            max_tokens=500
        )

        return self._parse_keywords(response.content)

    def _parse_keywords(self, content: str) -> list[Keyword]:
        """AI 응답 파싱과 검사"""
        data = extract_json(content, "{")
        if not isinstance(data, dict) or not isinstance(data.get("keywords"), list):
            return []

        keywords, seen = [], set()
        for kw in data["keywords"][:5]:
            if not isinstance(kw, dict) or not isinstance(kw.get("word"), str):
                continue

            word = kw["word"].strip()
            if not 0 < len(word) <= 20 or word in seen:
                continue

            sentiment = kw.get("sentiment")
            context = kw.get("context")
            seen.add(word)
            keywords.append(Keyword(
                word=word,
                sentiment=sentiment if sentiment in SENTIMENTS else "neutral",
                context=context[:100] if isinstance(context, str) else ""
            ))

        return keywords


class ProductKeywordAggregator:
    """상품별 키워드 집계"""

    async def aggregate(
        self,
        session: Session,
        product_id: int
    ) -> dict:
        """상품 키워드 집계"""

        # 분석된 리뷰 조회
        analyses = session.exec(
            select(ReviewAnalysis)
            .join(Review, Review.id == ReviewAnalysis.review_id)
            .where(Review.product_id == product_id, Review.is_flagged == False)
        ).all()

        # 키워드 집계: 같은 단어가 몇 번, 어떤 감정으로 나왔는지
        keyword_stats = {}

        for analysis in analyses:
            for kw in analysis.keywords:
                stats = keyword_stats.setdefault(kw["word"], {
                    "count": 0,
                    "positive": 0,
                    "negative": 0,
                    "neutral": 0
                })

                stats["count"] += 1
                stats[kw["sentiment"]] += 1

        # 정렬 및 반환 (같은 횟수면 단어 순)
        sorted_keywords = sorted(
            keyword_stats.items(),
            key=lambda x: (-x[1]["count"], x[0])
        )

        return {
            "keywords": [
                {"word": word, **stats}
                for word, stats in sorted_keywords[:20]
            ],
            "total_reviews": len(analyses)
        }

    async def get_keyword_trends(
        self,
        session: Session,
        product_id: int,
        days: int = 30
    ) -> list[dict]:
        """키워드 트렌드: 리뷰를 쓴 주(週)별로 센 키워드"""
        cutoff = datetime.now() - timedelta(days=days)

        rows = session.exec(
            select(ReviewAnalysis, Review.created_at)
            .join(Review, Review.id == ReviewAnalysis.review_id)
            .where(
                Review.product_id == product_id,
                Review.is_flagged == False,
                Review.created_at >= cutoff
            )
            .order_by(Review.created_at)
        ).all()

        # 주차별 키워드 변화. 연도를 함께 키로 써야 연말·연초에 순서가 뒤집히지 않습니다
        weekly_keywords = {}

        for analysis, created_at in rows:
            year, week, _ = created_at.isocalendar()
            counter = weekly_keywords.setdefault((year, week), Counter())

            for kw in analysis.keywords:
                counter[kw["word"]] += 1

        return [
            {"week": f"{year}-W{week:02d}", "keywords": dict(counter.most_common(5))}
            for (year, week), counter in sorted(weekly_keywords.items())
        ]


class KeywordCloudGenerator:
    """키워드 클라우드 데이터 생성"""

    async def generate(
        self,
        session: Session,
        product_id: int
    ) -> list[dict]:
        """워드 클라우드 데이터"""
        aggregator = ProductKeywordAggregator()
        result = await aggregator.aggregate(session, product_id)

        # 워드 클라우드 형식
        cloud_data = []

        for kw in result["keywords"]:
            # 크기는 빈도에 비례
            size = min(kw["count"] * 10, 100)

            # 색상은 감정에 따라
            if kw.get("positive", 0) > kw.get("negative", 0):
                color = "#4CAF50"  # 녹색 (긍정)
            elif kw.get("negative", 0) > kw.get("positive", 0):
                color = "#F44336"  # 빨강 (부정)
            else:
                color = "#9E9E9E"  # 회색 (중립)

            cloud_data.append({
                "text": kw["word"],
                "size": size,
                "color": color,
                "count": kw["count"]
            })

        return cloud_data


class CompetitorKeywordAnalyzer:
    """경쟁 상품 키워드 비교"""

    async def compare(
        self,
        session: Session,
        product_ids: list[int]
    ) -> dict:
        """여러 상품 키워드 비교"""
        aggregator = ProductKeywordAggregator()

        product_keywords = {}

        for pid in product_ids:
            result = await aggregator.aggregate(session, pid)
            product = session.get(Product, pid)

            product_keywords[pid] = {
                "name": product.name if product else f"상품 {pid}",
                "keywords": {
                    kw["word"]: kw["count"]
                    for kw in result["keywords"]
                }
            }

        # 공통 키워드 찾기
        all_keywords = set()
        for pk in product_keywords.values():
            all_keywords.update(pk["keywords"].keys())

        # 비교 테이블 생성
        comparison = []

        for keyword in all_keywords:
            row = {"keyword": keyword}
            for pid, pk in product_keywords.items():
                row[pk["name"]] = pk["keywords"].get(keyword, 0)
            comparison.append(row)

        # 빈도 합계로 정렬
        comparison.sort(
            key=lambda x: sum(v for k, v in x.items() if k != "keyword"),
            reverse=True
        )

        return {
            "products": [pk["name"] for pk in product_keywords.values()],
            "comparison": comparison[:20]
        }
