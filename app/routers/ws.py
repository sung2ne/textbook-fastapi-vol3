from fastapi import APIRouter, WebSocket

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
