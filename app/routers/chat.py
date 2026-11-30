from fastapi import APIRouter, Depends, HTTPException, status
from sqlmodel import Session
from app.database import get_session
from app.dependencies import get_current_user
from app.models import User, UserRole
from app.models.chat import ChatRoom, ChatRoomStatus
from app.schemas.chat import (
    ChatRoomCreate,
    ChatRoomResponse,
    ChatRoomList
)
from app.crud import chat as chat_crud
from app.services.chat_manager import chat_manager
from fastapi import Request
from fastapi.responses import HTMLResponse
from app.dependencies import get_templates
from fastapi import Query
from app.schemas.chat import MessageList, MessageResponse

router = APIRouter(prefix="/chat", tags=["chat"])


def room_response(room: ChatRoom, unread_count: int = 0) -> ChatRoomResponse:
    """채팅방 응답 만들기"""
    return ChatRoomResponse(
        id=room.id,
        customer_id=room.customer_id,
        agent_id=room.agent_id,
        status=room.status,
        title=room.title,
        created_at=room.created_at,
        updated_at=room.updated_at,
        unread_count=unread_count
    )


def get_accessible_room(session: Session, room_id: int, user: User) -> ChatRoom:
    """채팅방을 찾고, 참여자(고객·배정된 상담원) 또는 관리자인지 확인"""
    room = chat_crud.get_chat_room(session, room_id)

    if not room:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="채팅방을 찾을 수 없습니다."
        )

    if user.role != UserRole.ADMIN and user.id not in (room.customer_id, room.agent_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="접근 권한이 없습니다."
        )

    return room


@router.post("/rooms", response_model=ChatRoomResponse)
async def create_room(
    data: ChatRoomCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    """채팅방 생성 (고객)"""
    room = chat_crud.get_open_room(session, current_user.id)
    if not room:
        room = chat_crud.create_chat_room(
            session=session,
            customer_id=current_user.id,
            title=data.title
        )

    return room_response(room)


@router.get("/rooms", response_model=ChatRoomList)
async def get_rooms(
    status: ChatRoomStatus | None = None,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    """채팅방 목록"""
    is_agent = current_user.role == UserRole.ADMIN  # 관리자를 상담원으로 간주

    rooms = chat_crud.get_user_chat_rooms(
        session=session,
        user_id=current_user.id,
        is_agent=is_agent,
        status=status
    )

    room_responses = []
    for room in rooms:
        unread = chat_crud.get_unread_count(session, room.id, current_user.id)
        room_responses.append(room_response(room, unread))

    return ChatRoomList(rooms=room_responses, total=len(rooms))


@router.get("/rooms/{room_id}", response_model=ChatRoomResponse)
async def get_room(
    room_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    """채팅방 상세"""
    room = get_accessible_room(session, room_id, current_user)
    unread = chat_crud.get_unread_count(session, room.id, current_user.id)

    return room_response(room, unread)


@router.post("/rooms/{room_id}/join", response_model=ChatRoomResponse)
async def join_room(
    room_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    """채팅방 참여 (상담원)"""
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="상담원만 참여할 수 있습니다."
        )

    room = chat_crud.assign_agent(session, room_id, current_user.id)

    if not room:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="채팅방을 찾을 수 없거나 이미 상담 중입니다."
        )

    return room_response(room)


@router.post("/rooms/{room_id}/close", response_model=ChatRoomResponse)
async def close_room(
    room_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    """채팅방 종료 (고객, 상담원, 관리자)"""
    get_accessible_room(session, room_id, current_user)

    room = chat_crud.close_chat_room(session, room_id)

    await chat_manager.broadcast_to_room(
        room_id, {"type": "room_closed", "room_id": room_id}
    )

    return room_response(room)


@router.get("/rooms/{room_id}/view", response_class=HTMLResponse)
async def chat_room_page(
    request: Request,
    room_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    templates=Depends(get_templates)
):
    """채팅 화면 (참여자·관리자만)"""
    room = get_accessible_room(session, room_id, current_user)
    return templates.TemplateResponse(
        request,
        "chat_room.html",
        {"room_id": room.id, "room_title": room.title}
    )


@router.get("/rooms/{room_id}/messages", response_model=MessageList)
async def get_room_messages(
    room_id: int,
    limit: int = Query(50, ge=1, le=100),
    before_id: int | None = None,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    """채팅 메시지 조회"""
    # 채팅방 확인과 권한 확인
    get_accessible_room(session, room_id, current_user)

    # 메시지 조회
    messages = chat_crud.get_messages_with_sender(
        session=session,
        room_id=room_id,
        limit=limit,
        before_id=before_id
    )

    total = chat_crud.get_message_count(session, room_id)

    return MessageList(
        messages=[MessageResponse(**m) for m in messages],
        total=total
    )


@router.get("/rooms/{room_id}/messages/search")
async def search_room_messages(
    room_id: int,
    q: str = Query(..., min_length=1, max_length=100),
    limit: int = Query(20, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    """메시지 검색"""
    # 채팅방 확인과 권한 확인
    get_accessible_room(session, room_id, current_user)

    results = chat_crud.search_messages(
        session=session,
        room_id=room_id,
        keyword=q,
        limit=limit
    )

    return {"results": results, "keyword": q}


@router.post("/rooms/{room_id}/read")
async def mark_room_read(
    room_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    """채팅방 메시지 읽음 처리"""
    get_accessible_room(session, room_id, current_user)

    count = chat_crud.mark_room_messages_read(
        session=session,
        room_id=room_id,
        user_id=current_user.id
    )

    return {"read_count": count}


@router.get("/rooms/{room_id}/unread")
async def get_unread_count(
    room_id: int,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    """읽지 않은 메시지 수"""
    get_accessible_room(session, room_id, current_user)

    count = chat_crud.get_unread_count(
        session=session,
        room_id=room_id,
        user_id=current_user.id
    )

    return {"unread_count": count}
