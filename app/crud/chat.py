from datetime import datetime
from sqlmodel import Session, select, func
from app.models.chat import ChatRoom, ChatRoomStatus, Message, MessageType
from sqlmodel import Session, select, func, col
from app.models.chat import Message, ChatRoom
from app.models.user import User
from sqlalchemy import update
from sqlmodel import col


def create_chat_room(
    session: Session,
    customer_id: int,
    title: str = "상담 요청"
) -> ChatRoom:
    """채팅방 생성 (안내 메시지와 함께 한 번에 저장)"""
    room = ChatRoom(
        customer_id=customer_id,
        title=title
    )
    session.add(room)
    session.flush()  # room.id 를 얻는다 (아직 commit 전)

    create_system_message(
        session,
        room.id,
        "상담이 요청되었습니다. 상담원 연결을 기다려주세요."
    )
    session.commit()
    session.refresh(room)

    return room


def get_chat_room(session: Session, room_id: int) -> ChatRoom | None:
    """채팅방 조회"""
    return session.get(ChatRoom, room_id)


def get_open_room(session: Session, customer_id: int) -> ChatRoom | None:
    """고객의 대기·진행 중인 채팅방 (있으면 새로 만들지 않고 이것을 씁니다)"""
    query = select(ChatRoom).where(
        ChatRoom.customer_id == customer_id,
        ChatRoom.status != ChatRoomStatus.CLOSED
    )
    return session.exec(query).first()


def get_user_chat_rooms(
    session: Session,
    user_id: int,
    is_agent: bool = False,
    status: ChatRoomStatus | None = None
) -> list[ChatRoom]:
    """사용자의 채팅방 목록"""
    query = select(ChatRoom)

    if is_agent:
        # 상담원: 배정된 채팅방 + 대기 중인 채팅방
        query = query.where(
            (ChatRoom.agent_id == user_id) |
            (ChatRoom.status == ChatRoomStatus.WAITING)
        )
    else:
        # 고객: 본인의 채팅방
        query = query.where(ChatRoom.customer_id == user_id)

    if status:
        query = query.where(ChatRoom.status == status)

    query = query.order_by(ChatRoom.updated_at.desc())

    return session.exec(query).all()


def assign_agent(
    session: Session,
    room_id: int,
    agent_id: int
) -> ChatRoom | None:
    """상담원 배정 (대기 중인 방만, 이미 배정됐거나 없으면 None)"""
    room = session.exec(
        select(ChatRoom).where(ChatRoom.id == room_id).with_for_update()
    ).first()
    if not room or room.status != ChatRoomStatus.WAITING:
        return None

    room.agent_id = agent_id
    room.status = ChatRoomStatus.ACTIVE
    room.updated_at = datetime.now()
    session.commit()
    session.refresh(room)
    return room


def close_chat_room(session: Session, room_id: int) -> ChatRoom | None:
    """채팅방 종료"""
    room = session.get(ChatRoom, room_id)
    if room and room.status != ChatRoomStatus.CLOSED:
        room.status = ChatRoomStatus.CLOSED
        room.closed_at = datetime.now()
        room.updated_at = datetime.now()
        session.commit()
        session.refresh(room)
    return room


def get_unread_count(session: Session, room_id: int, user_id: int) -> int:
    """읽지 않은 메시지 수"""
    query = select(func.count(Message.id)).where(
        Message.room_id == room_id,
        Message.sender_id != user_id,
        Message.is_read == False
    )
    return session.exec(query).one()


def create_system_message(
    session: Session,
    room_id: int,
    content: str
) -> Message:
    """시스템 메시지 추가 (commit은 부르는 쪽에서 합니다)"""
    message = Message(
        room_id=room_id,
        sender_id=None,  # 시스템 발신자: 사용자 없음
        content=content,
        message_type=MessageType.SYSTEM,
        is_read=True  # 시스템 메시지는 기본 읽음
    )
    session.add(message)
    return message


def create_message(
    session: Session,
    room_id: int,
    sender_id: int,
    content: str,
    message_type: MessageType = MessageType.TEXT
) -> Message:
    """메시지 생성"""
    message = Message(
        room_id=room_id,
        sender_id=sender_id,
        content=content,
        message_type=message_type
    )
    session.add(message)

    # 채팅방 업데이트 시간 갱신
    room = session.get(ChatRoom, room_id)
    if room:
        room.updated_at = datetime.now()

    session.commit()
    session.refresh(message)
    return message


def get_messages(
    session: Session,
    room_id: int,
    limit: int = 50,
    before_id: int | None = None
) -> list[Message]:
    """메시지 목록 조회"""
    query = select(Message).where(Message.room_id == room_id)

    if before_id:
        query = query.where(Message.id < before_id)

    query = query.order_by(Message.id.desc()).limit(limit)

    messages = session.exec(query).all()
    return list(reversed(messages))  # 시간순 정렬


def get_messages_with_sender(
    session: Session,
    room_id: int,
    limit: int = 50,
    before_id: int | None = None
) -> list[dict]:
    """발신자 정보 포함 메시지 조회"""
    query = (
        select(Message, User.name.label("sender_name"))
        .outerjoin(User, Message.sender_id == User.id)
        .where(Message.room_id == room_id)
    )

    if before_id:
        query = query.where(Message.id < before_id)

    query = query.order_by(col(Message.id).desc()).limit(limit)

    results = session.exec(query).all()

    messages = []
    for message, sender_name in reversed(results):
        messages.append({
            "id": message.id,
            "room_id": message.room_id,
            "sender_id": message.sender_id,
            "sender_name": sender_name or "시스템",
            "content": message.content,
            "message_type": message.message_type.value,
            "is_read": message.is_read,
            "created_at": message.created_at.isoformat()
        })

    return messages


def get_message_count(session: Session, room_id: int) -> int:
    """채팅방의 전체 메시지 수"""
    query = select(func.count(Message.id)).where(Message.room_id == room_id)
    return session.exec(query).one()


def search_messages(
    session: Session,
    room_id: int,
    keyword: str,
    limit: int = 20
) -> list[dict]:
    """메시지 검색"""
    # LIKE 와일드카드(%, _)와 이스케이프 문자(\)를 글자 그대로 찾도록 막는다
    escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

    query = (
        select(Message, User.name.label("sender_name"))
        .outerjoin(User, Message.sender_id == User.id)
        .where(
            Message.room_id == room_id,
            col(Message.content).ilike(f"%{escaped}%", escape="\\")
        )
        .order_by(col(Message.created_at).desc())
        .limit(limit)
    )

    results = session.exec(query).all()

    return [
        {
            "id": message.id,
            "sender_id": message.sender_id,
            "sender_name": sender_name or "시스템",
            "content": message.content,
            "created_at": message.created_at.isoformat()
        }
        for message, sender_name in results
    ]


def delete_message(
    session: Session,
    message_id: int,
    user_id: int
) -> bool:
    """메시지 삭제 (본인만)"""
    message = session.get(Message, message_id)

    if not message or message.sender_id != user_id:
        return False

    # 내용을 삭제 표시로 변경 (실제 삭제 대신)
    message.content = "삭제된 메시지입니다."
    message.message_type = MessageType.SYSTEM

    session.commit()
    return True


def mark_messages_read(
    session: Session,
    room_id: int,
    user_id: int,
    message_ids: list[int]
) -> list[int]:
    """지정한 메시지 읽음 처리 (실제로 바뀐 번호를 돌려준다)"""
    messages = session.exec(
        select(Message).where(
            Message.room_id == room_id,       # 이 방의 메시지만
            Message.sender_id != user_id,     # 본인이 보낸 메시지는 제외
            Message.is_read == False,
            col(Message.id).in_(message_ids)
        )
    ).all()

    now = datetime.now()
    updated = [m.id for m in messages]
    for message in messages:
        message.is_read = True
        message.read_at = now
    session.commit()

    return updated


def mark_room_messages_read(
    session: Session,
    room_id: int,
    user_id: int
) -> int:
    """채팅방의 모든 메시지 읽음 처리"""
    stmt = (
        update(Message)
        .where(
            Message.room_id == room_id,
            Message.sender_id != user_id,
            Message.is_read == False
        )
        .values(is_read=True, read_at=datetime.now())
    )

    result = session.exec(stmt)
    session.commit()

    return result.rowcount


def get_unread_messages(
    session: Session,
    room_id: int,
    user_id: int
) -> list[Message]:
    """읽지 않은 메시지 목록"""
    query = select(Message).where(
        Message.room_id == room_id,
        Message.sender_id != user_id,
        Message.is_read == False
    ).order_by(Message.created_at)

    return session.exec(query).all()


def get_total_unread_count(session: Session, user_id: int) -> int:
    """전체 안읽은 메시지 수"""
    # 사용자의 채팅방들
    room_query = select(ChatRoom.id).where(
        (ChatRoom.customer_id == user_id) |
        (ChatRoom.agent_id == user_id)
    )
    room_ids = session.exec(room_query).all()

    if not room_ids:
        return 0

    # 안읽은 메시지 수
    count_query = select(func.count(Message.id)).where(
        col(Message.room_id).in_(room_ids),
        Message.sender_id != user_id,
        Message.is_read == False
    )

    return session.exec(count_query).one()
