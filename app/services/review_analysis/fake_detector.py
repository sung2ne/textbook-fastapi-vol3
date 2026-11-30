import logging
import re
from dataclasses import dataclass, field
from datetime import datetime

from sqlmodel import Session, select

from app.database import engine
from app.models import Review, User
from app.services.ai import ai_service
from app.services.ai.guard import (
    UNTRUSTED_RULE, clamp_number, extract_json, fill_template, wrap_untrusted
)
from app.services.review_analysis.summarizer import str_list

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = "당신은 상품 리뷰가 조작되었는지 판단하는 도우미입니다.\n" + UNTRUSTED_RULE


@dataclass
class FakeDetectionResult:
    """가짜 리뷰 탐지 결과"""
    is_suspicious: bool
    fake_score: float  # 0.0 ~ 1.0
    reasons: list[str] = field(default_factory=list)
    confidence: float = 0.8


FAKE_DETECTION_PROMPT = """다음 리뷰가 가짜(조작)일 가능성을 분석하세요.

{review}

평점: {rating}점
작성자 정보: 가입일 {days_since_joined}일 전, 총 {total_reviews}개 리뷰 작성

판단 기준:
1. 지나친 칭찬/비난 (과장된 표현)
2. 구체적인 사용 경험 없음
3. 상품과 무관한 내용
4. 부자연스러운 문체 (AI/봇 의심)
5. 마케팅 문구 포함

JSON 객체만 출력하세요. 코드 블록으로 감싸거나 다른 설명을 붙이지 마세요.
{"fake_score": 0.0에서 1.0 사이(높을수록 가짜 의심), "reasons": ["의심 이유1", "의심 이유2"], "confidence": 0.0에서 1.0 사이}
"""


class FakeReviewDetector:
    """가짜 리뷰 탐지기"""

    # 의심 패턴
    SUSPICIOUS_PATTERNS = [
        (r'(최고){2,}|(대박){2,}|(강추){2,}', "과도한 반복 표현"),
        (r'[!]{3,}', "과도한 느낌표"),
        (r'(http|www\.)', "URL 포함"),
        (r'톡\s*문의|카톡|연락주세요', "연락처 유도"),
    ]

    # 범주별 점수. 걸린 범주마다 한 번씩 더하고, AI 점수는 최대 AI_MAX까지 더합니다.
    WEIGHTS = {"pattern": 0.3, "user": 0.4, "time": 0.1}
    AI_MAX = 0.5
    AI_TRIGGER = 0.3  # 규칙으로 얻은 점수가 이 값 이상일 때만 AI를 부릅니다
    SUSPICIOUS_AT = 0.5

    async def detect(self, review_id: int, use_ai: bool = True) -> FakeDetectionResult:
        """가짜 리뷰 탐지. DB는 필요한 값을 읽을 때만 짧게 엽니다."""
        facts = self._collect_facts(review_id)
        if facts is None:
            return FakeDetectionResult(is_suspicious=False, fake_score=0.0)

        reasons = []
        score = 0.0

        # 1. 패턴 기반 검사
        found = self._check_patterns(facts["content"])
        if found:
            reasons.extend(found)
            score += self.WEIGHTS["pattern"]

        # 2. 사용자 행동 검사
        found = self._check_user_behavior(facts)
        if found:
            reasons.extend(found)
            score += self.WEIGHTS["user"]

        # 3. 시간 패턴 검사 (약한 신호)
        found = self._check_time_pattern(facts["created_at"])
        if found:
            reasons.extend(found)
            score += self.WEIGHTS["time"]

        # 4. AI 분석 (의심스러운 경우만)
        if use_ai and score >= self.AI_TRIGGER:
            ai_result = await self._analyze_by_ai(facts)
            score += self.AI_MAX * ai_result.fake_score
            if ai_result.fake_score > 0.5:
                reasons.extend(ai_result.reasons)

        # 신호가 늘면 점수도 늘어납니다. 1을 넘지 않게만 자릅니다.
        fake_score = min(score, 1.0)

        return FakeDetectionResult(
            is_suspicious=fake_score >= self.SUSPICIOUS_AT,
            fake_score=fake_score,
            reasons=reasons[:5],  # 최대 5개
            confidence=0.8
        )

    def _collect_facts(self, review_id: int) -> dict | None:
        """리뷰와 작성자 이력을 한 번에 읽어 값으로 복사합니다."""
        with Session(engine) as session:
            review = session.get(Review, review_id)
            if review is None:
                return None

            user = session.get(User, review.user_id)
            user_reviews = session.exec(
                select(Review.rating, Review.created_at).where(Review.user_id == review.user_id)
            ).all()

            return {
                "content": review.content,
                "rating": review.rating,
                "created_at": review.created_at,
                "user_created_at": user.created_at if user else None,
                "user_reviews": [(rating, created) for rating, created in user_reviews],
            }

    def _check_patterns(self, content: str) -> list[str]:
        """패턴 기반 검사"""
        reasons = []

        for pattern, reason in self.SUSPICIOUS_PATTERNS:
            if re.search(pattern, content):
                reasons.append(reason)

        return reasons

    def _check_user_behavior(self, facts: dict) -> list[str]:
        """사용자 행동 검사"""
        reasons = []

        # 신규 계정 (리뷰를 쓴 시각 기준 가입 7일 이내)
        joined = facts["user_created_at"]
        if joined is not None and (facts["created_at"] - joined).days < 7:
            reasons.append("신규 가입 계정")

        user_reviews = facts["user_reviews"]

        # 모든 리뷰가 5점 (리뷰가 세 개 이상일 때)
        if len(user_reviews) >= 3 and all(rating == 5 for rating, _ in user_reviews):
            reasons.append("모든 리뷰가 최고점")

        # 이 리뷰를 쓴 날 다량 작성
        same_day_reviews = [
            created for _, created in user_reviews
            if created.date() == facts["created_at"].date()
        ]
        if len(same_day_reviews) >= 5:
            reasons.append("하루 다량 작성")

        return reasons

    def _check_time_pattern(self, created_at: datetime) -> list[str]:
        """시간 패턴 검사"""
        reasons = []

        # 새벽 시간 작성: 야간 근무자나 해외 거주자도 있으므로 약한 신호로만 셉니다
        if 2 <= created_at.hour <= 5:
            reasons.append("새벽 시간대 작성")

        return reasons

    async def _analyze_by_ai(self, facts: dict) -> FakeDetectionResult:
        """AI 분석. 실패하면 AI 신호가 없는 것으로 봅니다(점수를 만들어 내지 않습니다)."""
        joined = facts["user_created_at"]
        prompt = fill_template(
            FAKE_DETECTION_PROMPT,
            review=wrap_untrusted("리뷰", facts["content"]),
            rating=str(facts["rating"]),
            days_since_joined=str((facts["created_at"] - joined).days if joined else 0),
            total_reviews=str(len(facts["user_reviews"]))
        )

        try:
            response = await ai_service.chat(
                messages=[{"role": "user", "content": prompt}],
                system=SYSTEM_PROMPT,
                small=True,
                max_tokens=400
            )

            return self._parse_ai_result(response.content)

        except Exception as e:
            logger.error("가짜 리뷰 AI 분석 실패: %s", type(e).__name__)
            return FakeDetectionResult(is_suspicious=False, fake_score=0.0, confidence=0.0)

    def _parse_ai_result(self, content: str) -> FakeDetectionResult:
        """AI 응답 파싱과 검사"""
        data = extract_json(content, "{")
        if not isinstance(data, dict):
            return FakeDetectionResult(is_suspicious=False, fake_score=0.0, confidence=0.0)

        fake_score = clamp_number(data.get("fake_score"), 0.0, 1.0)

        return FakeDetectionResult(
            is_suspicious=fake_score >= 0.5,
            fake_score=fake_score,
            reasons=str_list(data.get("reasons"), limit=3),
            confidence=clamp_number(data.get("confidence"), 0.0, 1.0, default=0.5)
        )


class BulkFakeDetector:
    """대량 가짜 리뷰 탐지"""

    async def scan_product(
        self,
        session: Session,
        product_id: int,
        max_reviews: int = 50
    ) -> dict:
        """상품 리뷰 스캔 (규칙 기반)"""
        detector = FakeReviewDetector()

        reviews = session.exec(
            select(Review)
            .where(Review.product_id == product_id)
            .order_by(Review.created_at.desc())
            .limit(max_reviews)
        ).all()

        suspicious_reviews = []
        total_fake_score = 0

        for review in reviews:
            result = await detector.detect(review.id, use_ai=False)
            total_fake_score += result.fake_score

            if result.is_suspicious:
                suspicious_reviews.append({
                    "review_id": review.id,
                    "content": review.content[:100],
                    "fake_score": result.fake_score,
                    "reasons": result.reasons
                })

        avg_fake_score = total_fake_score / len(reviews) if reviews else 0

        return {
            "total_reviews": len(reviews),
            "suspicious_count": len(suspicious_reviews),
            "suspicious_ratio": len(suspicious_reviews) / len(reviews) if reviews else 0,
            "average_fake_score": avg_fake_score,
            "suspicious_reviews": suspicious_reviews[:10],
            "alert": avg_fake_score > 0.3  # 평균 가짜 점수가 0.3을 넘으면 경고
        }


class SimilarReviewDetector:
    """유사 리뷰 탐지"""

    async def find_duplicates(
        self,
        session: Session,
        threshold: float = 0.8
    ) -> list[dict]:
        """유사 리뷰 그룹 찾기"""
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        # 최근 리뷰 조회
        reviews = session.exec(
            select(Review)
            .order_by(Review.created_at.desc())
            .limit(1000)
        ).all()

        if len(reviews) < 2:
            return []

        # TF-IDF 벡터화
        texts = [r.content for r in reviews]
        vectorizer = TfidfVectorizer(token_pattern=r"(?u)\b\w+\b")
        vectors = vectorizer.fit_transform(texts)

        # 유사도 계산
        similarity_matrix = cosine_similarity(vectors)

        # 유사 쌍 찾기
        similar_groups = []
        checked = set()

        for i in range(len(reviews)):
            if i in checked:
                continue

            similar = [i]
            for j in range(i + 1, len(reviews)):
                if similarity_matrix[i][j] >= threshold:
                    similar.append(j)
                    checked.add(j)

            if len(similar) > 1:
                similar_groups.append({
                    "reviews": [
                        {
                            "id": reviews[idx].id,
                            "content": reviews[idx].content[:100],
                            "user_id": reviews[idx].user_id
                        }
                        for idx in similar
                    ],
                    "similarity": float(similarity_matrix[similar[0]][similar[1]])
                })

        return similar_groups
