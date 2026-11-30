import logging
from datetime import datetime, timedelta

from sqlalchemy import case, delete
from sqlmodel import Session, func, select

from app.database import engine
from app.models import ChatLog

logger = logging.getLogger(__name__)

MAX_LOG_TEXT = 2000   # 한 칸에 저장하는 최대 글자 수
RETENTION_DAYS = 30   # 로그를 보관하는 기간


class ChatLogger:
    """대화 로깅"""

    async def log(
        self,
        user_id: int,
        session_id: str,
        user_message: str,
        bot_response: str,
        intent_type: str | None,
        tool_used: str | None,
        response_time_ms: int,
        variant: str | None = None
    ):
        """대화 로그 저장. 로그를 남기지 못해도 대화는 끊지 않는다"""
        try:
            with Session(engine) as session:
                session.add(ChatLog(
                    user_id=user_id,
                    session_id=session_id[:100],
                    user_message=user_message[:MAX_LOG_TEXT],
                    bot_response=bot_response[:MAX_LOG_TEXT],
                    intent_type=intent_type,
                    tool_used=tool_used,
                    response_time_ms=response_time_ms,
                    variant=variant
                ))
                session.commit()
        except Exception as e:
            logger.warning("대화 로그 저장 실패: %s", type(e).__name__)

    def get_failed_intents(self, days: int = 7) -> list[dict]:
        """분류 실패한 의도 조회 (최근 100건)"""
        since = datetime.now() - timedelta(days=days)

        with Session(engine) as session:
            logs = session.exec(
                select(ChatLog)
                .where(ChatLog.intent_type == "unknown", ChatLog.created_at >= since)
                .order_by(ChatLog.created_at.desc())
                .limit(100)
            ).all()

            return [
                {
                    "message": log.user_message,
                    "response": log.bot_response,
                    "created_at": log.created_at
                }
                for log in logs
            ]

    def variant_stats(self, days: int = 7) -> list[dict]:
        """변형별 대화 수, 분류 실패 비율, 평균 응답 시간"""
        since = datetime.now() - timedelta(days=days)
        unknown = func.sum(case((ChatLog.intent_type == "unknown", 1), else_=0))

        with Session(engine) as session:
            rows = session.exec(
                select(
                    ChatLog.variant,
                    func.count(ChatLog.id),
                    unknown,
                    func.avg(ChatLog.response_time_ms)
                )
                .where(ChatLog.created_at >= since)
                .group_by(ChatLog.variant)
            ).all()

        return [
            {
                "variant": variant,
                "count": count,
                "unknown_rate": round(unknown_count / count, 3),
                "avg_response_ms": round(float(avg_ms))
            }
            for variant, count, unknown_count, avg_ms in rows
        ]

    def delete_old_logs(self, days: int = RETENTION_DAYS) -> int:
        """보관 기간이 지난 로그 삭제. 지운 행 수를 돌려준다"""
        cutoff = datetime.now() - timedelta(days=days)

        with Session(engine) as session:
            result = session.exec(delete(ChatLog).where(ChatLog.created_at < cutoff))
            session.commit()
            return result.rowcount


chat_logger = ChatLogger()
