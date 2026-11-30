from datetime import datetime
from enum import Enum
from sqlmodel import Field, Relationship, SQLModel


class ChatRoomStatus(str, Enum):
    WAITING = "waiting"
    ACTIVE = "active"
    CLOSED = "closed"


class MessageType(str, Enum):
    TEXT = "text"           # 일반 텍스트
    IMAGE = "image"         # 이미지
    FILE = "file"           # 파일
    SYSTEM = "system"       # 시스템 메시지


class ChatRoom(SQLModel, table=True):
    """채팅방"""
    __tablename__ = "chat_rooms"

    id: int | None = Field(default=None, primary_key=True)

    # 고객 (채팅방 생성자)
    customer_id: int = Field(foreign_key="users.id", index=True)

    # 상담원 (배정된 후 설정)
    agent_id: int | None = Field(default=None, foreign_key="users.id", index=True)

    # 상태
    status: ChatRoomStatus = Field(default=ChatRoomStatus.WAITING)

    # 제목 (상담 주제)
    title: str = Field(default="상담 요청", max_length=100)

    # 타임스탬프
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    closed_at: datetime | None = Field(default=None)

    # 관계
    messages: list["Message"] = Relationship(back_populates="room")


class Message(SQLModel, table=True):
    """채팅 메시지"""
    __tablename__ = "messages"

    id: int | None = Field(default=None, primary_key=True)

    # 채팅방
    room_id: int = Field(foreign_key="chat_rooms.id", index=True)

    # 발신자 (시스템 메시지는 None)
    sender_id: int | None = Field(default=None, foreign_key="users.id")

    # 메시지 내용
    content: str
    message_type: MessageType = Field(default=MessageType.TEXT)

    # 읽음 상태
    is_read: bool = Field(default=False)
    read_at: datetime | None = Field(default=None)

    # 타임스탬프
    created_at: datetime = Field(default_factory=datetime.now)

    # 관계
    room: ChatRoom = Relationship(back_populates="messages")
