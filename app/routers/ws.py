from fastapi import APIRouter, WebSocket
from fastapi import WebSocketDisconnect
from app.services.websocket import manager
import json
from fastapi import Request
from fastapi.responses import HTMLResponse
from app.templating import templates
from sqlmodel import Session
from app.database import engine
from app.services.chat_manager import chat_manager
from app.services.online_users import mark_online, mark_offline
from app.services.ws_auth import (
    get_ws_user, ws_reject, WS_FORBIDDEN, WS_NOT_FOUND
)
from app.services.ws_guard import (
    read_event, send_error, RateLimit, MAX_MESSAGE_LENGTH
)
from app.crud import chat as chat_crud
from app.models.chat import ChatRoomStatus
from app.schemas.chat import WSMessageType
from datetime import datetime
from app.services.notification_manager import notification_manager

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/chat/{room_id}")
async def websocket_chat(websocket: WebSocket, room_id: int):
    """채팅 WebSocket"""
    # 1. 출처와 로그인 확인 (실패하면 get_ws_user가 연결을 닫아 준다)
    user = await get_ws_user(websocket)
    if user is None:
        return

    # 2. 채팅방과 권한 확인 (DB 세션은 이 블록 안에서만 쓰고 바로 닫는다)
    reject = None
    with Session(engine) as db:
        room = chat_crud.get_chat_room(db, room_id)
        if room is None:
            reject = (WS_NOT_FOUND, "채팅방이 없습니다")
        elif not user.is_admin and user.id not in (room.customer_id, room.agent_id):
            reject = (WS_FORBIDDEN, "권한이 없습니다")
    if reject:
        await ws_reject(websocket, *reject)
        return

    # 3. 연결과 입장 알림 (같은 사용자의 다른 탭이 이미 있으면 알리지 않는다)
    first_tab = not chat_manager.is_user_online(room_id, user.id)
    conn = await chat_manager.connect(websocket, room_id, user.id, user.name)
    limiter = RateLimit(max_events=30, per_seconds=10)

    try:
        await mark_online(room_id, user.id, user.name)
        # 연결 직후 최근 메시지를 이 연결에만 보낸다 (try 안이라 끊겨도 finally가 정리한다)
        with Session(engine) as db:
            history = chat_crud.get_messages_with_sender(
                session=db,
                room_id=room_id,
                limit=50
            )
        await websocket.send_json({"type": "history", "messages": history})
        # 입장 알림도 try 안에서 보낸다 (도중에 끊겨도 finally가 정리한다)
        if first_tab:
            await chat_manager.broadcast_to_room(
                room_id,
                {
                    "type": "user_joined",
                    "user_id": user.id,
                    "user_name": user.name,
                    "online_users": chat_manager.get_room_users(room_id)
                }
            )

        while True:
            # 4. 메시지 수신: 속도 제한, 형식 검사
            data = await read_event(websocket)
            if not limiter.allow():
                await websocket.close(code=1008, reason="메시지를 너무 빠르게 보내고 있습니다")
                break
            if data is None:
                await send_error(websocket, "잘못된 메시지 형식입니다.")
                continue

            msg_type = data.get("type")

            if msg_type == WSMessageType.SEND_MESSAGE:
                content = data.get("content")
                if not isinstance(content, str):
                    continue
                # NUL 문자(\u0000)는 PostgreSQL이 저장하지 못하므로 지운다. 지운 뒤에 빈 글인지 본다
                content = content.replace("\x00", "").strip()
                if not content:
                    continue
                try:
                    content.encode("utf-8")  # 짝 없는 서로게이트(\ud800)는 UTF-8로 바꿀 수 없다
                except UnicodeEncodeError:
                    await send_error(websocket, "저장할 수 없는 글자가 들어 있습니다.")
                    continue
                if len(content) > MAX_MESSAGE_LENGTH:
                    await send_error(websocket, f"메시지는 {MAX_MESSAGE_LENGTH}자까지 보낼 수 있습니다.")
                    continue

                # 메시지 저장: 저장하는 순간만 DB를 연다. 방송할 내용은 세션이 열린 동안 만든다
                payload = None
                with Session(engine) as db:
                    room = chat_crud.get_chat_room(db, room_id)
                    if room is not None and room.status != ChatRoomStatus.CLOSED:
                        message = chat_crud.create_message(
                            session=db,
                            room_id=room_id,
                            sender_id=user.id,
                            content=content
                        )
                        payload = {
                            "id": message.id,
                            "room_id": message.room_id,
                            "sender_id": message.sender_id,
                            "sender_name": user.name,
                            "content": message.content,
                            "message_type": message.message_type.value,
                            "created_at": message.created_at.isoformat()
                        }

                if payload is None:
                    await send_error(websocket, "종료된 상담입니다.")
                    continue

                # 방 전체에 전송
                await chat_manager.broadcast_to_room(room_id, {"type": "new_message", "message": payload})

            elif msg_type == WSMessageType.TYPING:
                is_typing = data.get("is_typing") is True

                await chat_manager.broadcast_to_room(
                    room_id,
                    {
                        "type": "user_typing",
                        "user_id": user.id,
                        "user_name": user.name,
                        "is_typing": is_typing
                    },
                    exclude_user=user.id
                )

            elif msg_type == WSMessageType.READ_MESSAGES:
                # 특정 메시지 읽음 처리
                raw_ids = data.get("message_ids")
                if not isinstance(raw_ids, list) or len(raw_ids) > 100:
                    await send_error(websocket, "message_ids는 100개 이하의 목록이어야 합니다.")
                    continue
                message_ids = [
                    i for i in raw_ids
                    if isinstance(i, int) and not isinstance(i, bool)
                ]

                with Session(engine) as db:
                    updated = chat_crud.mark_messages_read(db, room_id, user.id, message_ids)

                # 실제로 읽음 처리된 번호만 상대에게 알림
                if updated:
                    await chat_manager.broadcast_to_room(
                        room_id,
                        {
                            "type": "messages_read",
                            "message_ids": updated,
                            "read_by": user.id,
                            "read_at": datetime.now().isoformat()
                        },
                        exclude_user=user.id
                    )

            elif msg_type == WSMessageType.READ_ALL:
                # 모든 메시지 읽음 처리
                with Session(engine) as db:
                    count = chat_crud.mark_room_messages_read(db, room_id, user.id)

                if count > 0:
                    await chat_manager.broadcast_to_room(
                        room_id,
                        {
                            "type": "all_messages_read",
                            "read_by": user.id,
                            "read_at": datetime.now().isoformat()
                        },
                        exclude_user=user.id
                    )

            else:
                await send_error(websocket, "알 수 없는 메시지 종류입니다.")

    except WebSocketDisconnect:
        pass

    finally:
        # 5. 어떤 이유로 끝나든 연결을 정리하고, 마지막 탭이 닫혔을 때만 퇴장을 알린다
        chat_manager.disconnect(room_id, conn)
        if not chat_manager.is_user_online(room_id, user.id):
            await mark_offline(room_id, user.id)
            await chat_manager.broadcast_to_room(
                room_id,
                {
                    "type": "user_left",
                    "user_id": user.id,
                    "user_name": user.name,
                    "online_users": chat_manager.get_room_users(room_id)
                }
            )


@router.websocket("/ws/notifications")
async def websocket_notifications(websocket: WebSocket):
    """알림 WebSocket"""
    # 1. 출처와 로그인 확인 (실패하면 get_ws_user가 연결을 닫아 준다)
    user = await get_ws_user(websocket)
    if user is None:
        return

    # 2. 연결 (수락은 connect가 한다)
    conn = await notification_manager.connect(websocket, user.id)

    limiter = RateLimit(max_events=30, per_seconds=10)

    try:
        # 3. 연결 성공 메시지 (연결 직후에 클라이언트가 끊어도 finally가 정리하도록 try 안에서 보낸다)
        await websocket.send_json({
            "type": "connected",
            "message": "알림 연결되었습니다."
        })

        while True:
            # 4. 클라이언트 메시지 대기 (Ping/Pong 또는 명령)
            data = await read_event(websocket)
            if not limiter.allow():
                await websocket.close(code=1008, reason="메시지를 너무 빠르게 보내고 있습니다")
                break
            if data is None:
                await send_error(websocket, "잘못된 메시지 형식입니다.")
                continue

            msg_type = data.get("type")

            if msg_type == "ping":
                await websocket.send_json({"type": "pong"})

            elif msg_type == "mark_read":
                # 알림 읽음 처리 (DB는 처리하는 동안만 연다)
                notification_id = data.get("notification_id")
                if not isinstance(notification_id, int) or isinstance(notification_id, bool):
                    await send_error(websocket, "notification_id는 정수여야 합니다.")
                    continue

                from app.crud import notification as notif_crud  # Ch 03에서 만든다
                with Session(engine) as db:
                    found = notif_crud.mark_as_read(db, notification_id, user.id)

                if found:
                    await websocket.send_json({
                        "type": "read_success",
                        "notification_id": notification_id
                    })
                else:
                    await send_error(websocket, "알림을 찾을 수 없습니다.")

            else:
                await send_error(websocket, "알 수 없는 메시지 종류입니다.")

    except WebSocketDisconnect:
        pass

    finally:
        # 어떤 이유로 끝나든 이 연결만 정리한다 (같은 사용자의 다른 연결은 그대로)
        notification_manager.disconnect(user.id, conn)
