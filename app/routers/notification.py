from fastapi import APIRouter, Depends, HTTPException, status, Query
from sqlmodel import Session

from app.database import get_session
from app.dependencies import get_current_user_optional
from app.models.user import User
from app.models.notification import NotificationType
from app.schemas.notification import (
    NotificationResponse,
    NotificationList,
    NotificationSettingUpdate
)
from app.crud import notification as notif_crud
from datetime import datetime
from sqlmodel import select
from app.models.notification import UserDevice
from app.schemas.notification import DeviceRegister

router = APIRouter(prefix="/api/notifications", tags=["notifications-api"])


async def get_api_user(
    user: User | None = Depends(get_current_user_optional)
) -> User:
    """API용 로그인 확인: 로그인하지 않았으면 401"""
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="로그인이 필요합니다."
        )
    return user


@router.get("", response_model=NotificationList)
async def get_notifications(
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    unread_only: bool = False,
    type: NotificationType | None = None,
    current_user: User = Depends(get_api_user),
    session: Session = Depends(get_session)
):
    """알림 목록 조회"""
    types = [type] if type else None

    notifications = notif_crud.get_notifications(
        session=session,
        user_id=current_user.id,
        limit=limit,
        offset=offset,
        unread_only=unread_only,
        notification_types=types
    )

    total = notif_crud.get_total_count(
        session, current_user.id, unread_only, types
    )
    unread_count = notif_crud.get_unread_count(session, current_user.id)

    return NotificationList(
        notifications=[NotificationResponse.model_validate(n) for n in notifications],
        total=total,
        unread_count=unread_count
    )


@router.get("/unread-count")
async def get_unread_count(
    current_user: User = Depends(get_api_user),
    session: Session = Depends(get_session)
):
    """읽지 않은 알림 수"""
    count = notif_crud.get_unread_count(session, current_user.id)
    return {"unread_count": count}


@router.post("/{notification_id}/read")
async def mark_notification_read(
    notification_id: int,
    current_user: User = Depends(get_api_user),
    session: Session = Depends(get_session)
):
    """알림 읽음 처리"""
    success = notif_crud.mark_as_read(
        session=session,
        notification_id=notification_id,
        user_id=current_user.id
    )

    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="알림을 찾을 수 없습니다."
        )

    return {"status": "success"}


@router.post("/read-all")
async def mark_all_notifications_read(
    current_user: User = Depends(get_api_user),
    session: Session = Depends(get_session)
):
    """모든 알림 읽음 처리"""
    count = notif_crud.mark_all_as_read(session, current_user.id)
    return {"read_count": count}


@router.delete("/{notification_id}")
async def delete_notification(
    notification_id: int,
    current_user: User = Depends(get_api_user),
    session: Session = Depends(get_session)
):
    """알림 삭제"""
    success = notif_crud.delete_notification(
        session=session,
        notification_id=notification_id,
        user_id=current_user.id
    )

    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="알림을 찾을 수 없습니다."
        )

    return {"status": "deleted"}


@router.get("/settings")
async def get_notification_settings(
    current_user: User = Depends(get_api_user),
    session: Session = Depends(get_session)
):
    """알림 설정 조회"""
    setting = notif_crud.get_notification_setting(session, current_user.id)
    return setting


@router.patch("/settings")
async def update_notification_settings(
    data: NotificationSettingUpdate,
    current_user: User = Depends(get_api_user),
    session: Session = Depends(get_session)
):
    """알림 설정 업데이트 (보낸 항목만 바꾼다)"""
    setting = notif_crud.update_notification_setting(
        session=session,
        user_id=current_user.id,
        **data.model_dump(exclude_unset=True)
    )
    return setting


@router.post("/devices/register")
async def register_device(
    data: DeviceRegister,
    current_user: User = Depends(get_api_user),
    session: Session = Depends(get_session)
):
    """FCM 토큰 등록"""
    # 기존 토큰 확인 (같은 기기에서 다른 계정으로 로그인하면 주인을 바꾼다)
    existing = session.exec(
        select(UserDevice).where(UserDevice.fcm_token == data.fcm_token)
    ).first()

    if existing:
        existing.user_id = current_user.id
        existing.last_used_at = datetime.now()
        session.add(existing)
    else:
        session.add(UserDevice(
            user_id=current_user.id,
            fcm_token=data.fcm_token,
            device_type=data.device_type
        ))

    session.commit()

    return {"status": "registered"}


@router.delete("/devices/{fcm_token}")
async def unregister_device(
    fcm_token: str,
    current_user: User = Depends(get_api_user),
    session: Session = Depends(get_session)
):
    """FCM 토큰 삭제"""
    device = session.exec(
        select(UserDevice).where(
            UserDevice.fcm_token == fcm_token,
            UserDevice.user_id == current_user.id
        )
    ).first()

    if device:
        session.delete(device)
        session.commit()

    return {"status": "unregistered"}
