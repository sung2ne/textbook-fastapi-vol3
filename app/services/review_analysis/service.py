import logging

from sqlmodel import Session, select

from app.database import engine
from app.models import Review, ReviewAnalysis, SentimentType
from app.services.review_analysis.sentiment import SentimentAnalyzer
from app.services.review_analysis.keywords import KeywordExtractor
from app.services.review_analysis.summarizer import RepresentativeReviewSelector
from app.services.review_analysis.summary_service import product_summary_service
from app.services.review_analysis.fake_detector import FakeReviewDetector

logger = logging.getLogger(__name__)


class ReviewAnalysisService:
    """리뷰 분석 서비스"""

    def __init__(self):
        self.sentiment_analyzer = SentimentAnalyzer()
        self.keyword_extractor = KeywordExtractor()
        self.fake_detector = FakeReviewDetector()

    async def analyze_review(self, review_id: int) -> ReviewAnalysis | None:
        """리뷰 분석 및 저장. 이미 분석했거나 리뷰가 없으면 건너뜁니다."""
        with Session(engine) as session:
            review = session.get(Review, review_id)
            if review is None:
                return None
            existing = session.exec(
                select(ReviewAnalysis).where(ReviewAnalysis.review_id == review_id)
            ).first()
            if existing:
                return existing
            content = review.content

        # 감정 분석, 키워드 추출, 가짜 리뷰 탐지 (DB 세션을 쥐지 않은 채 AI를 기다립니다)
        sentiment_result = await self.sentiment_analyzer.analyze(content)
        keywords = await self.keyword_extractor.extract(content)
        fake_result = await self.fake_detector.detect(review_id)

        # 분석 결과 저장
        analysis = ReviewAnalysis(
            review_id=review_id,
            sentiment=SentimentType(sentiment_result.sentiment),
            sentiment_score=sentiment_result.score,
            keywords=[{"word": k.word, "sentiment": k.sentiment} for k in keywords],
            fake_score=fake_result.fake_score,
            fake_reasons=fake_result.reasons
        )
        with Session(engine) as session:
            session.add(analysis)
            session.commit()
            session.refresh(analysis)

        return analysis


review_analysis_service = ReviewAnalysisService()


async def analyze_in_background(review_id: int):
    """응답을 보낸 뒤 실행되는 분석. 실패해도 응답에는 영향이 없고, 로그에는 오류의 종류만 남깁니다."""
    try:
        analysis = await review_analysis_service.analyze_review(review_id)
        if analysis is None:
            return

        with Session(engine) as session:
            product_id = session.get(Review, review_id).product_id

        await product_summary_service.update_stats(product_id)
        await product_summary_service.refresh_summary(product_id)
        await RepresentativeReviewSelector().refresh(product_id)
    except Exception as e:
        logger.error("리뷰 분석 실패(review_id=%s): %s", review_id, type(e).__name__)
