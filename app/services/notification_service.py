import json
import logging

from sqlmodel import Session

from app.models.notification import Notification, NotificationType
from app.redis import publish
from app.services.channels import Channels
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
