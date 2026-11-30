import logging
from datetime import datetime, timedelta

from sqlmodel import Session, select, func

from app.database import engine
from app.models import ProductReviewSummary, Review, ReviewAnalysis, SentimentType
from app.services.review_analysis.keywords import ProductKeywordAggregator
from app.services.review_analysis.summarizer import ReviewSummarizer

logger = logging.getLogger(__name__)

SUMMARY_TTL = timedelta(days=1)  # 요약 글을 다시 만드는 간격


class ProductSummaryService:
    """상품별 요약·통계 저장"""

    def get_summary(self, session: Session, product_id: int) -> ProductReviewSummary | None:
        """저장된 요약 조회 (AI를 부르지 않습니다)"""
        return session.exec(
            select(ProductReviewSummary).where(ProductReviewSummary.product_id == product_id)
        ).first()

    def _get_or_new(self, session: Session, product_id: int) -> ProductReviewSummary:
        summary = self.get_summary(session, product_id)
        if summary is None:
            summary = ProductReviewSummary(product_id=product_id)
            session.add(summary)

        return summary

    async def update_stats(self, product_id: int):
        """리뷰 수·평균 평점·감정 수·주요 키워드를 다시 계산해 저장"""
        with Session(engine) as session:
            visible = (Review.product_id == product_id, Review.is_flagged == False)

            total, avg_rating = session.exec(
                select(func.count(Review.id), func.avg(Review.rating)).where(*visible)
            ).one()

            def count_sentiment(sentiment: SentimentType) -> int:
                return session.exec(
                    select(func.count(ReviewAnalysis.id))
                    .join(Review, Review.id == ReviewAnalysis.review_id)
                    .where(*visible, ReviewAnalysis.sentiment == sentiment)
                ).one()

            keywords = (await ProductKeywordAggregator().aggregate(session, product_id))["keywords"]

            summary = self._get_or_new(session, product_id)
            summary.total_reviews = total
            summary.average_rating = round(float(avg_rating or 0), 2)
            summary.positive_count = count_sentiment(SentimentType.POSITIVE)
            summary.negative_count = count_sentiment(SentimentType.NEGATIVE)
            summary.top_keywords = [
                {"word": k["word"], "count": k["count"]} for k in keywords[:10]
            ]
            summary.updated_at = datetime.now()
            session.commit()

    async def refresh_summary(self, product_id: int, force: bool = False) -> bool:
        """요약 글을 만들어 저장. 최근에 만들었으면 건너뜁니다(force가 아니면). 만들었으면 True."""
        with Session(engine) as session:
            current = self.get_summary(session, product_id)
            if current and current.total_reviews == 0:
                # 보이는 리뷰가 하나도 없으면(모두 표시된 경우 포함) 옛 요약 글을 비웁니다
                current.summary, current.pros, current.cons = "", [], []
                current.summary_generated_at = None
                session.commit()
                return False
            fresh = (
                current is not None
                and current.summary_generated_at is not None
                and datetime.now() - current.summary_generated_at < SUMMARY_TTL
            )
            if fresh and not force:
                return False

        # AI를 기다리는 동안은 세션을 닫아 둡니다
        result = await ReviewSummarizer().summarize_product(product_id)

        with Session(engine) as session:
            summary = self._get_or_new(session, product_id)
            summary.summary = result.summary
            summary.pros = result.pros
            summary.cons = result.cons
            summary.summary_generated_at = datetime.now()
            summary.updated_at = datetime.now()
            session.commit()

        return True


product_summary_service = ProductSummaryService()
