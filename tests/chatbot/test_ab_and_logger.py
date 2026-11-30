import random
import uuid
from datetime import datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.database import engine
from app.models import ChatLog, User
from app.services.chatbot.ab_test import ab_test
from app.services.chatbot.logger import ChatLogger


def test_same_user_always_gets_same_variant_and_split_is_roughly_even():
    first = {uid: ab_test.get_variant("system_prompt", uid).name for uid in range(1000)}
    again = {uid: ab_test.get_variant("system_prompt", uid).name for uid in range(1000)}

    assert first == again
    assert 400 < sum(1 for name in first.values() if name == "formal") < 600


def test_assignment_does_not_touch_global_random_state():
    random.seed(5)
    before = random.getstate()

    ab_test.get_variant("system_prompt", 42)

    assert random.getstate() == before


@pytest.mark.asyncio
async def test_logger_saves_truncated_text_and_aggregates_by_variant():
    """개발 DB에 임시 사용자와 로그를 만들고 끝나면 지운다"""
    chat_logger = ChatLogger()
    email = f"log-{uuid.uuid4().hex[:8]}@example.com"

    with Session(engine) as session:
        user = User(email=email, name="로그시험", hashed_password="x")
        session.add(user)
        session.commit()
        user_id = user.id

    try:
        await chat_logger.log(user_id, "s1", "가" * 3000, "나" * 3000, "unknown", None, 100, variant="formal")
        await chat_logger.log(user_id, "s1", "안녕", "안녕하세요", "general_chat", None, 300, variant="formal")

        stats = {s["variant"]: s for s in chat_logger.variant_stats(days=1)}
        assert stats["formal"]["count"] >= 2
        assert chat_logger.get_failed_intents(days=1)[0]["message"] == "가" * 2000

        # 보관 기간(30일)이 지난 로그만 지워지는지 본다. 한 건을 31일 전으로 돌려 놓는다
        with Session(engine) as session:
            old_log = session.exec(
                select(ChatLog).where(ChatLog.user_id == user_id, ChatLog.intent_type == "general_chat")
            ).one()
            old_log.created_at = datetime.now() - timedelta(days=31)
            session.add(old_log)
            session.commit()

        assert chat_logger.delete_old_logs() >= 1

        with Session(engine) as session:
            left = session.exec(select(ChatLog).where(ChatLog.user_id == user_id)).all()
            assert [log.intent_type for log in left] == ["unknown"]   # 새 로그는 남는다
    finally:
        with Session(engine) as session:
            for log in session.exec(select(ChatLog).where(ChatLog.user_id == user_id)).all():
                session.delete(log)
            session.delete(session.get(User, user_id))
            session.commit()
