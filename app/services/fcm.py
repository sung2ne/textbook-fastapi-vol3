import asyncio
import logging
from pathlib import Path

import firebase_admin
from firebase_admin import credentials, messaging

from app.config import settings

logger = logging.getLogger(__name__)


def init_firebase() -> bool:
    """Firebase 초기화 (앱 시작 때 1회). 서비스 계정 키 파일이 없으면 푸시를 끄고 False를 돌려준다."""
    try:
        firebase_admin.get_app()
        return True  # 이미 초기화됨
    except ValueError:
        pass

    if not Path(settings.FIREBASE_CREDENTIALS_PATH).is_file():
        return False

    cred = credentials.Certificate(settings.FIREBASE_CREDENTIALS_PATH)
    firebase_admin.initialize_app(cred)
    return True


class FCMService:
    """Firebase Cloud Messaging 서비스"""

    @staticmethod
    async def send_to_tokens(
        tokens: list[str],
        data: dict[str, str]
    ) -> dict:
        """다수 디바이스에 푸시 알림 전송 (data 메시지)"""
        if not tokens:
            return {"success": 0, "failure": 0, "failed_tokens": []}

        try:
            message = messaging.MulticastMessage(data=data, tokens=tokens)

            # Admin SDK의 전송 함수는 동기 함수라 별도 스레드에서 실행한다
            # (async 함수 안에서 바로 부르면 FCM이 느릴 때 이벤트 루프 전체가 멈춘다)
            response = await asyncio.to_thread(
                messaging.send_each_for_multicast, message
            )
        except Exception:
            # 초기화가 안 됐거나 FCM에 닿지 못한 경우. 푸시가 실패해도 알림 자체는 이미 저장·전달되었다
            logger.exception("FCM 전송 실패")
            return {"success": 0, "failure": len(tokens), "failed_tokens": []}

        # 등록이 해제된 토큰(UnregisteredError)만 지운다. 일시 장애나 할당량 초과로
        # 실패한 토큰까지 지우면 사용자의 기기 등록이 소리 없이 사라진다
        failed_tokens = [
            tokens[i]
            for i, resp in enumerate(response.responses)
            if isinstance(resp.exception, messaging.UnregisteredError)
        ]

        return {
            "success": response.success_count,
            "failure": response.failure_count,
            "failed_tokens": failed_tokens
        }


fcm_service = FCMService()
