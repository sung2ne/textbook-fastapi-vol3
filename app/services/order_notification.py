import logging

from sqlmodel import Session

from app.models import OrderStatus
from app.models.notification import NotificationType
from app.services.notification_service import notification_service

logger = logging.getLogger(__name__)

# 주문 상태가 바뀔 때 보내는 알림 유형
STATUS_NOTIFICATIONS = {
    OrderStatus.PAID: NotificationType.ORDER_PAID,
    OrderStatus.PREPARING: NotificationType.ORDER_PREPARING,
    OrderStatus.SHIPPING: NotificationType.ORDER_SHIPPING,
    OrderStatus.DELIVERED: NotificationType.ORDER_DELIVERED,
    OrderStatus.CANCELLED: NotificationType.ORDER_CANCELLED,
}


class OrderNotificationService:
    """주문 관련 알림 서비스 (order는 id, user_id, order_number, status를 가진 주문 객체)"""

    @staticmethod
    async def _notify(session: Session, order, notification_type: NotificationType):
        try:
            return await notification_service.send(
                session=session,
                user_id=order.user_id,
                notification_type=notification_type,
                reference_id=order.id,
                order_number=order.order_number
            )
        except Exception:
            # 알림 때문에 주문 처리가 실패하면 안 된다
            session.rollback()
            logger.exception("주문 알림 실패: order_number=%s", order.order_number)
            return None

    @staticmethod
    async def on_order_placed(session: Session, order):
        """주문 접수 알림"""
        return await OrderNotificationService._notify(
            session, order, NotificationType.ORDER_PLACED
        )

    @staticmethod
    async def on_status_changed(session: Session, order):
        """주문 상태가 바뀐 뒤 부른다. 알림이 없는 상태(결제 대기)는 보내지 않는다."""
        notification_type = STATUS_NOTIFICATIONS.get(order.status)
        if notification_type is None:
            return None
        return await OrderNotificationService._notify(session, order, notification_type)


order_notification = OrderNotificationService()
