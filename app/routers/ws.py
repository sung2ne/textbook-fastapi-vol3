from fastapi import APIRouter, WebSocket
from fastapi import WebSocketDisconnect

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
