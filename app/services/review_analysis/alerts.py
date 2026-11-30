from datetime import datetime, timedelta

from sqlmodel import Session, select

from app.models import Review, ReviewAnalysis, SentimentType


class ReviewAlertService:
    """리뷰 알림 서비스"""

    async def check_alerts(
        self,
        session: Session,
        product_id: int
    ) -> list[dict]:
        """알림 조건 확인"""
        alerts = []

        # 최근 24시간 분석
        cutoff = datetime.now() - timedelta(hours=24)

        analyses = session.exec(
            select(ReviewAnalysis)
            .join(Review, Review.id == ReviewAnalysis.review_id)
            .where(
                Review.product_id == product_id,
                Review.is_flagged == False,
                Review.created_at >= cutoff
            )
        ).all()

        if not analyses:
            return alerts

        # 1. 부정 리뷰 급증
        negative_count = sum(
            1 for a in analyses if a.sentiment == SentimentType.NEGATIVE
        )
        negative_ratio = negative_count / len(analyses)

        if negative_ratio > 0.3:
            alerts.append({
                "type": "negative_spike",
                "severity": "high",
                "message": f"부정 리뷰 비율이 {negative_ratio:.0%}입니다",
                "count": negative_count
            })

        # 2. 가짜 리뷰 의심
        suspicious_count = sum(1 for a in analyses if a.fake_score >= 0.5)
        if suspicious_count >= 3:
            alerts.append({
                "type": "fake_reviews",
                "severity": "medium",
                "message": f"의심 리뷰 {suspicious_count}개 감지",
                "count": suspicious_count
            })

        # 3. 특정 키워드 급증 (예: "불량", "환불")
        warning_keywords = ["불량", "환불", "사기", "최악"]
        keyword_counts = {}

        for a in analyses:
            for kw in a.keywords:
                word = kw["word"]
                if word in warning_keywords:
                    keyword_counts[word] = keyword_counts.get(word, 0) + 1

        for kw, count in keyword_counts.items():
            if count >= 3:
                alerts.append({
                    "type": "keyword_spike",
                    "severity": "medium",
                    "message": f"'{kw}' 키워드 {count}회 언급",
                    "keyword": kw
                })

        return alerts
