import asyncio
from dataclasses import dataclass

from app.services.ai import ai_service
from app.services.ai.guard import (
    UNTRUSTED_RULE, clamp_number, extract_json, fill_template, wrap_untrusted
)
from app.services.ai.utils import AIResponseError

SENTIMENTS = ("positive", "negative", "neutral")

SYSTEM_PROMPT = "당신은 상품 리뷰를 분석하는 도우미입니다.\n" + UNTRUSTED_RULE


@dataclass
class SentimentResult:
    """감정 분석 결과"""
    sentiment: str  # positive, negative, neutral
    score: float  # -1.0 ~ 1.0
    confidence: float  # 0.0 ~ 1.0
    aspects: dict[str, str] | None = None  # 측면별 감정


SENTIMENT_PROMPT = """다음 리뷰의 감정을 분석하세요.

{review}

JSON 객체만 출력하세요. 코드 블록으로 감싸거나 다른 설명을 붙이지 마세요.
{"sentiment": "positive, negative, neutral 중 하나", "score": -1.0에서 1.0 사이의 숫자(음수는 부정, 양수는 긍정), "confidence": 0.0에서 1.0 사이의 확신도, "aspects": {"언급된 측면": "positive, negative, neutral 중 하나"}}

측면 예시: 배송, 품질, 가격, 디자인, 서비스 등
"""

# 부정 표현이 들어 있으면 단어 포함 여부만으로 판단할 수 없습니다
NEGATIONS = ("않", "안", "못", "없", "아니", "아님", "비추", "별로")


def clean_aspects(raw) -> dict[str, str] | None:
    """모델이 준 측면 정보에서 허용한 형식만 남깁니다."""
    if not isinstance(raw, dict):
        return None

    cleaned = {}
    for name, value in list(raw.items())[:6]:
        if isinstance(name, str) and 0 < len(name) <= 20 and value in SENTIMENTS:
            cleaned[name] = value

    return cleaned or None


class SentimentAnalyzer:
    """감정 분석기"""

    async def analyze(self, review_text: str) -> SentimentResult:
        """단일 리뷰 감정 분석. AI 호출이 실패하면 예외를 그대로 올립니다."""

        # 1. 규칙 기반 빠른 분석 시도
        rule_result = self._analyze_by_rules(review_text)
        if rule_result and rule_result.confidence >= 0.9:
            return rule_result

        # 2. AI 분석
        return await self._analyze_by_ai(review_text)

    def _analyze_by_rules(self, text: str) -> SentimentResult | None:
        """규칙 기반 분석 (빠른 처리). 부정 표현이 있으면 판단하지 않습니다."""
        if any(n in text for n in NEGATIONS):
            return None

        text_lower = text.lower()

        # 긍정 키워드
        positive_words = [
            "좋아요", "좋습니다", "최고", "만족", "추천", "빠른", "친절",
            "깔끔", "편해요", "예쁘", "훌륭", "감사", "굿", "대박"
        ]

        # 부정 키워드
        negative_words = [
            "별로", "실망", "불만", "느린", "불친절", "불량", "환불",
            "후회", "최악", "쓰레기", "짜증", "화나", "비싸"
        ]

        pos_count = sum(1 for w in positive_words if w in text_lower)
        neg_count = sum(1 for w in negative_words if w in text_lower)

        total = pos_count + neg_count

        if total == 0:
            return None  # 규칙으로 판단 불가

        score = (pos_count - neg_count) / max(total, 1)

        # 명확한 경우만 반환
        if abs(score) >= 0.5 and total >= 2:
            return SentimentResult(
                sentiment="positive" if score > 0 else "negative",
                score=score,
                confidence=0.9 if abs(score) >= 0.7 else 0.8
            )

        return None

    async def _analyze_by_ai(self, text: str) -> SentimentResult:
        """AI 기반 분석. 실패를 중립으로 바꾸지 않고 예외를 올립니다."""
        prompt = fill_template(SENTIMENT_PROMPT, review=wrap_untrusted("리뷰", text))

        response = await ai_service.chat(
            messages=[{"role": "user", "content": prompt}],
            system=SYSTEM_PROMPT,
            small=True,  # 짧은 분류는 저가 모델로 충분합니다
            max_tokens=400
        )

        return self._parse_response(response.content)

    def _parse_response(self, content: str) -> SentimentResult:
        """AI 응답 파싱과 검사"""
        data = extract_json(content, "{")
        if not isinstance(data, dict):
            raise AIResponseError("감정 분석 응답의 형식이 올바르지 않습니다.")

        sentiment = data.get("sentiment")
        if sentiment not in SENTIMENTS:  # "mixed", "Positive" 같은 값
            sentiment = "neutral"

        return SentimentResult(
            sentiment=sentiment,
            score=clamp_number(data.get("score"), -1.0, 1.0),
            confidence=clamp_number(data.get("confidence"), 0.0, 1.0, default=0.5),
            aspects=clean_aspects(data.get("aspects"))
        )

    async def analyze_batch(
        self,
        reviews: list[str],
        batch_size: int = 10
    ) -> list[SentimentResult]:
        """배치 분석. 한 번에 batch_size건씩 동시에 요청합니다."""
        results = []

        for i in range(0, len(reviews), batch_size):
            batch = reviews[i:i + batch_size]
            tasks = [self.analyze(review) for review in batch]
            batch_results = await asyncio.gather(*tasks)
            results.extend(batch_results)

        return results


class AspectSentimentAnalyzer:
    """측면별 감정 분석"""

    ASPECTS = ["품질", "배송", "가격", "디자인", "서비스", "포장"]

    ASPECT_PROMPT = """리뷰에서 다음 측면들의 감정을 분석하세요.

측면: {aspects}

{review}

JSON 객체만 출력하세요. 코드 블록으로 감싸거나 다른 설명을 붙이지 마세요. 키는 위 측면 이름만 쓰세요.
{"측면이름": {"mentioned": true 또는 false, "sentiment": "positive, negative, neutral 중 하나", "text": "관련 문장"}}
"""

    async def analyze(
        self,
        review_text: str,
        aspects: list[str] | None = None
    ) -> dict[str, dict]:
        """측면별 분석"""
        aspects = aspects or self.ASPECTS

        prompt = fill_template(
            self.ASPECT_PROMPT,
            aspects=", ".join(aspects),
            review=wrap_untrusted("리뷰", review_text)
        )

        response = await ai_service.chat(
            messages=[{"role": "user", "content": prompt}],
            system=SYSTEM_PROMPT,
            small=True,
            max_tokens=600
        )

        return self._parse_aspect_response(response.content, aspects)

    def _parse_aspect_response(
        self,
        content: str,
        aspects: list[str]
    ) -> dict[str, dict]:
        """응답 파싱: 허용한 측면과 값만 받아들입니다."""
        result = {
            aspect: {"mentioned": False, "sentiment": "neutral", "text": ""}
            for aspect in aspects
        }

        data = extract_json(content, "{")
        if not isinstance(data, dict):
            return result

        for aspect, info in data.items():
            if aspect not in result or not isinstance(info, dict):
                continue

            sentiment = info.get("sentiment")
            text = info.get("text")
            result[aspect] = {
                "mentioned": info.get("mentioned") is True,
                "sentiment": sentiment if sentiment in SENTIMENTS else "neutral",
                "text": text[:100] if isinstance(text, str) else ""
            }

        return result


class SentimentScorer:
    """감정 점수 계산"""

    def calculate_product_sentiment(
        self,
        analyses: list[SentimentResult]
    ) -> dict:
        """상품의 전체 감정 점수"""
        if not analyses:
            return {"score": 0, "positive_ratio": 0, "distribution": {}, "total_reviews": 0}

        # 평균 점수
        scores = [a.score for a in analyses]
        avg_score = sum(scores) / len(scores)

        # 분포
        distribution = {
            "positive": sum(1 for a in analyses if a.sentiment == "positive"),
            "negative": sum(1 for a in analyses if a.sentiment == "negative"),
            "neutral": sum(1 for a in analyses if a.sentiment == "neutral")
        }

        # 긍정 비율
        total = len(analyses)
        positive_ratio = distribution["positive"] / total if total else 0

        return {
            "score": avg_score,
            "positive_ratio": positive_ratio,
            "distribution": distribution,
            "total_reviews": total
        }

    def calculate_aspect_scores(
        self,
        aspect_analyses: list[dict[str, dict]]
    ) -> dict[str, dict]:
        """측면별 점수 집계"""
        aspect_scores = {}

        for analysis in aspect_analyses:
            for aspect, info in analysis.items():
                if not info.get("mentioned"):
                    continue

                if aspect not in aspect_scores:
                    aspect_scores[aspect] = {
                        "positive": 0,
                        "negative": 0,
                        "neutral": 0,
                        "total": 0
                    }

                sentiment = info.get("sentiment")
                if sentiment not in SENTIMENTS:  # 모르는 값에서 KeyError가 나지 않게
                    sentiment = "neutral"
                aspect_scores[aspect][sentiment] += 1
                aspect_scores[aspect]["total"] += 1

        # 점수 계산
        for aspect, counts in aspect_scores.items():
            total = counts["total"]
            if total > 0:
                counts["score"] = (
                    counts["positive"] - counts["negative"]
                ) / total

        return aspect_scores
