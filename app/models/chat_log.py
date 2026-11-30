from datetime import datetime

from sqlmodel import Field, SQLModel


class ChatLog(SQLModel, table=True):
    """챗봇 대화 로그"""
    __tablename__ = "chat_logs"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    session_id: str = Field(max_length=100)
    user_message: str
    bot_response: str
    intent_type: str | None = Field(default=None, max_length=50, index=True)
    tool_used: str | None = Field(default=None, max_length=50)
    response_time_ms: int
    variant: str | None = Field(default=None, max_length=50)  # A/B 테스트 변형 이름
    created_at: datetime = Field(default_factory=datetime.now, index=True)
