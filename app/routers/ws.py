from fastapi import APIRouter, WebSocket
from fastapi import WebSocketDisconnect
from app.services.websocket import manager
import json
from fastapi import Request
from fastapi.responses import HTMLResponse
from app.templating import templates

router = APIRouter(tags=["websocket"])


@router.websocket("/ws/hello")
async def websocket_hello(websocket: WebSocket):
    """간단한 WebSocket 테스트"""
    # 1. 연결 수락
    await websocket.accept()

    # 2. 환영 메시지 전송
    await websocket.send_text("WebSocket에 연결되었습니다!")

    # 3. 연결 종료
    await websocket.close()


@router.websocket("/ws/echo")
async def websocket_echo(websocket: WebSocket):
    """에코 서버 - 받은 메시지를 그대로 반환"""
    await websocket.accept()
    print("클라이언트 연결됨")

    try:
        while True:
            # 메시지 수신
            message = await websocket.receive_text()
            print(f"받음: {message}")

            # 메시지 반환 (에코)
            await websocket.send_text(message)

    except WebSocketDisconnect:
        print("클라이언트 연결 종료")


@router.websocket("/ws/chat/{room_id}/{user_id}")
async def websocket_chat(
    websocket: WebSocket,
    room_id: str,
    user_id: str
):
    """사용자 정보가 있는 채팅 서버"""
    conn = await manager.connect(websocket, room_id, user_id)

    # 입장 알림
    users = manager.get_room_users(room_id)
    await manager.broadcast_to_room(
        json.dumps({
            "type": "join",
            "user_id": user_id,
            "users": users,
            "message": f"{user_id}님이 입장했습니다."
        }),
        room_id
    )

    try:
        while True:
            data = await websocket.receive_json()

            # 메시지 브로드캐스트
            await manager.broadcast_to_room(
                json.dumps({
                    "type": "message",
                    "user_id": user_id,
                    "content": data.get("content", "")
                }),
                room_id
            )

    except WebSocketDisconnect:
        pass

    finally:
        # 어떤 이유로 끝나든 연결을 정리합니다
        manager.disconnect(room_id, conn)

        # 퇴장 알림
        users = manager.get_room_users(room_id)
        if users:
            await manager.broadcast_to_room(
                json.dumps({
                    "type": "leave",
                    "user_id": user_id,
                    "users": users,
                    "message": f"{user_id}님이 퇴장했습니다."
                }),
                room_id
            )


@router.get("/chat-test", response_class=HTMLResponse)
async def chat_test_page(request: Request):
    """채팅 테스트 페이지"""
    return templates.TemplateResponse(request, "chat_test.html")
