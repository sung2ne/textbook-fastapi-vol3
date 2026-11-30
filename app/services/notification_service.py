import json
import logging
from datetime import datetime

from sqlmodel import Session
from sqlmodel import select

from app.models.notification import Notification, NotificationType
from app.models.notification import NotificationSetting, UserDevice
from app.redis import publish
from app.services.channels import Channels
from app.services.fcm import fcm_service
from app.services.notification_templates import get_notification_content

logger = logging.getLogger(__name__)


class NotificationService:
    """알림 서비스"""

    @staticmethod
    async def send(
        session: Session,
        user_id: int,
        notification_type: NotificationType,
        reference_id: int | None = None,
        **template_kwargs
    ) -> Notification:
        """알림 발송"""

        # 1. 템플릿에서 내용 생성
        content = get_notification_content(notification_type, **template_kwargs)

        # 2. DB에 저장
        notification = Notification(
            user_id=user_id,
            type=notification_type,
            title=content["title"],
            message=content["message"],
            link=content["link"],
            reference_id=reference_id
        )
        session.add(notification)
        session.commit()
        session.refresh(notification)

        # 3. Redis로 실시간 전달 (실패해도 저장은 끝났으므로 로그만 남긴다)
        try:
            await NotificationService._publish(notification)
        except Exception:
            logger.exception("알림 발행 실패: notification_id=%s", notification.id)

        # 4. 푸시 알림 전송 (실패해도 같은 이유로 로그만 남긴다)
        try:
            await NotificationService._send_push(session, notification)
        except Exception:
            logger.exception("푸시 발송 실패: notification_id=%s", notification.id)

        return notification

    @staticmethod
    async def _publish(notification: Notification):
        """Redis로 알림 발행"""
        channel = Channels.user_notification(notification.user_id)

        # REST 응답(NotificationResponse)과 같은 필드 이름을 쓴다
        payload = {
            "type": "notification",
            "data": {
                "id": notification.id,
                "type": notification.type.value,
                "title": notification.title,
                "message": notification.message,
                "link": notification.link,
                "reference_id": notification.reference_id,
                "is_read": False,
                "created_at": notification.created_at.isoformat()
            }
        }

        await publish(channel, json.dumps(payload, ensure_ascii=False))

    @staticmethod
    def _in_quiet_hours(setting: NotificationSetting, hour: int) -> bool:
        """방해 금지 시간인지 (시작 시각 포함, 끝 시각 미포함)"""
        start, end = setting.quiet_hours_start, setting.quiet_hours_end
        if start is None or end is None or start == end:
            return False
        if start < end:
            return start <= hour < end
        return hour >= start or hour < end  # 자정을 넘기는 구간

    @staticmethod
    async def _send_push(session: Session, notification: Notification):
        """FCM 푸시 알림 전송"""
        # 사용자 설정 확인
        setting = session.exec(
            select(NotificationSetting).where(
                NotificationSetting.user_id == notification.user_id
            )
        ).first()

        if setting:
            if not setting.push_enabled:
                return
            if NotificationService._in_quiet_hours(setting, datetime.now().hour):
                return

        # 사용자의 FCM 토큰 조회
        devices = session.exec(
            select(UserDevice).where(UserDevice.user_id == notification.user_id)
        ).all()

        if not devices:
            return

        tokens = [d.fcm_token for d in devices]

        # 푸시 전송 (data 값은 모두 문자열이어야 한다)
        result = await fcm_service.send_to_tokens(
            tokens=tokens,
            data={
                "notification_id": str(notification.id),
                "type": notification.type.value,
                "title": notification.title,
                "body": notification.message,
                "link": notification.link or ""
            }
        )

        # 등록이 해제된 토큰 삭제
        if result["failed_tokens"]:
            for token in result["failed_tokens"]:
                device = session.exec(
                    select(UserDevice).where(UserDevice.fcm_token == token)
                ).first()
                if device:
                    session.delete(device)

            session.commit()

    @staticmethod
    async def send_batch(
        session: Session,
        user_ids: list[int],
        notification_type: NotificationType,
        **template_kwargs
    ) -> list[Notification]:
        """다수 사용자에게 알림 발송"""
        notifications = []

        for user_id in user_ids:
            notification = await NotificationService.send(
                session=session,
                user_id=user_id,
                notification_type=notification_type,
                **template_kwargs
            )
            notifications.append(notification)

        return notifications


# 편의 함수
notification_service = NotificationService()
