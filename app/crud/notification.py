from datetime import datetime, timedelta

from sqlalchemy import delete, update
from sqlmodel import Session, select, func, col

from app.models.notification import Notification, NotificationType, NotificationSetting


def _conditions(
    user_id: int,
    unread_only: bool = False,
    notification_types: list[NotificationType] | None = None
) -> list:
    """목록과 개수 조회가 함께 쓰는 조건"""
    conditions = [Notification.user_id == user_id]

    if unread_only:
        conditions.append(col(Notification.is_read).is_(False))

    if notification_types:
        conditions.append(col(Notification.type).in_(notification_types))

    return conditions


def create_notification(
    session: Session,
    user_id: int,
    notification_type: NotificationType,
    title: str,
    message: str,
    link: str | None = None,
    reference_id: int | None = None
) -> Notification:
    """알림 생성"""
    notification = Notification(
        user_id=user_id,
        type=notification_type,
        title=title,
        message=message,
        link=link,
        reference_id=reference_id
    )
    session.add(notification)
    session.commit()
    session.refresh(notification)
    return notification


def get_notifications(
    session: Session,
    user_id: int,
    limit: int = 20,
    offset: int = 0,
    unread_only: bool = False,
    notification_types: list[NotificationType] | None = None
) -> list[Notification]:
    """알림 목록 조회 (최신순)"""
    query = select(Notification).where(
        *_conditions(user_id, unread_only, notification_types)
    )
    query = query.order_by(col(Notification.created_at).desc(), col(Notification.id).desc())
    query = query.offset(offset).limit(limit)

    return session.exec(query).all()


def get_total_count(
    session: Session,
    user_id: int,
    unread_only: bool = False,
    notification_types: list[NotificationType] | None = None
) -> int:
    """조건에 맞는 전체 알림 수 (페이지 크기와 무관)"""
    query = select(func.count(Notification.id)).where(
        *_conditions(user_id, unread_only, notification_types)
    )
    return session.exec(query).one()


def get_notification(
    session: Session,
    notification_id: int,
    user_id: int
) -> Notification | None:
    """알림 단건 조회"""
    query = select(Notification).where(
        Notification.id == notification_id,
        Notification.user_id == user_id
    )
    return session.exec(query).first()


def get_unread_count(session: Session, user_id: int) -> int:
    """읽지 않은 알림 수"""
    return get_total_count(session, user_id, unread_only=True)


def mark_as_read(
    session: Session,
    notification_id: int,
    user_id: int
) -> bool:
    """알림 읽음 처리"""
    notification = get_notification(session, notification_id, user_id)

    if not notification:
        return False

    if not notification.is_read:
        notification.is_read = True
        notification.read_at = datetime.now()
        session.commit()

    return True


def mark_all_as_read(session: Session, user_id: int) -> int:
    """모든 알림 읽음 처리"""
    stmt = (
        update(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.is_read == False
        )
        .values(is_read=True, read_at=datetime.now())
    )

    result = session.exec(stmt)
    session.commit()

    return result.rowcount


def delete_notification(
    session: Session,
    notification_id: int,
    user_id: int
) -> bool:
    """알림 삭제"""
    notification = get_notification(session, notification_id, user_id)

    if not notification:
        return False

    session.delete(notification)
    session.commit()
    return True


def delete_old_notifications(
    session: Session,
    user_id: int,
    days: int = 30
) -> int:
    """오래된 알림 삭제"""
    cutoff = datetime.now() - timedelta(days=days)

    stmt = (
        delete(Notification)
        .where(
            Notification.user_id == user_id,
            Notification.created_at < cutoff
        )
    )

    result = session.exec(stmt)
    session.commit()

    return result.rowcount


# null로 되돌릴 수 있는 설정 (나머지는 켜기/끄기라 null이 될 수 없다)
NULLABLE_SETTINGS = {"quiet_hours_start", "quiet_hours_end"}


def get_notification_setting(
    session: Session,
    user_id: int
) -> NotificationSetting:
    """알림 설정 조회 (없으면 생성)"""
    query = select(NotificationSetting).where(
        NotificationSetting.user_id == user_id
    )
    setting = session.exec(query).first()

    if not setting:
        setting = NotificationSetting(user_id=user_id)
        session.add(setting)
        session.commit()
        session.refresh(setting)

    return setting


def update_notification_setting(
    session: Session,
    user_id: int,
    **kwargs
) -> NotificationSetting:
    """알림 설정 업데이트 (kwargs에 있는 항목만 바꾼다)"""
    setting = get_notification_setting(session, user_id)

    for key, value in kwargs.items():
        if not hasattr(setting, key):
            continue
        if value is None and key not in NULLABLE_SETTINGS:
            continue
        setattr(setting, key, value)

    session.commit()
    session.refresh(setting)

    return setting
