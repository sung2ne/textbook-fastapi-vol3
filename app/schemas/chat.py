from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from app.models.chat import ChatRoomStatus, MessageType
from enum import Enum


# ChatRoom 스키마
class ChatRoomCreate(BaseModel):
    title: str = Field(default="상담 요청", min_length=1, max_length=100)


class ChatRoomResponse(BaseModel):
    id: int
    customer_id: int
    agent_id: int | None
    status: ChatRoomStatus
    title: str
    created_at: datetime
    updated_at: datetime
    unread_count: int = 0

    model_config = ConfigDict(from_attributes=True)


class ChatRoomList(BaseModel):
    rooms: list[ChatRoomResponse]
    total: int


# Message 스키마
class MessageCreate(BaseModel):
    content: str
    message_type: MessageType = MessageType.TEXT


class MessageResponse(BaseModel):
    id: int
    room_id: int
    sender_id: int | None = None  # 시스템 메시지는 발신자가 없음
    sender_name: str = ""
    content: str
    message_type: MessageType
    is_read: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class MessageList(BaseModel):
    messages: list[MessageResponse]
    total: int


class WSMessageType(str, Enum):
    # 클라이언트 → 서버
    SEND_MESSAGE = "send_message"      # 메시지 전송
    READ_MESSAGES = "read_messages"    # 특정 메시지 읽음 처리 (message_ids)
    READ_ALL = "read_all"              # 방의 모든 메시지 읽음 처리
    TYPING = "typing"                  # 입력 중 여부 (is_typing)

    # 서버 → 클라이언트
    HISTORY = "history"                # 연결 직후 최근 메시지
    NEW_MESSAGE = "new_message"        # 새 메시지
    MESSAGES_READ = "messages_read"    # 상대가 특정 메시지를 읽음
    ALL_MESSAGES_READ = "all_messages_read"  # 상대가 모든 메시지를 읽음
    USER_TYPING = "user_typing"        # 상대방이 입력 중
    USER_JOINED = "user_joined"        # 사용자 입장
    USER_LEFT = "user_left"            # 사용자 퇴장
    ROOM_CLOSED = "room_closed"        # 채팅방 종료
    ERROR = "error"                    # 잘못된 요청에 대한 안내
