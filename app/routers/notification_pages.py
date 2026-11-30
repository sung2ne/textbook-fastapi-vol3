from fastapi import APIRouter, Depends, Query, Request
from sqlmodel import Session

from app.crud import notification as notif_crud
from app.database import get_session
from app.dependencies import get_current_user, get_templates
from app.models.notification import NotificationType
from app.models.user import User

router = APIRouter(tags=["notification-pages"])

PAGE_SIZE = 20

# 필터 탭이 걸러 내는 알림 유형
FILTER_TYPES = {
    "order": [t for t in NotificationType if t.value.startswith("order_")],
    "coupon": [t for t in NotificationType if t.value.startswith("coupon_")],
}


@router.get("/notifications")
async def notifications_page(
    request: Request,
    filter: str | None = None,
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    templates = Depends(get_templates)
):
    """알림 목록 페이지"""
    notifications = notif_crud.get_notifications(
        session=session,
        user_id=current_user.id,
        limit=PAGE_SIZE + 1,  # 한 건 더 읽어서 다음 쪽이 있는지 확인
        offset=offset,
        unread_only=filter == "unread",
        notification_types=FILTER_TYPES.get(filter)
    )

    return templates.TemplateResponse(
        request,
        "notifications/index.html",
        {
            "notifications": notifications[:PAGE_SIZE],
            "filter": filter,
            "next_offset": offset + PAGE_SIZE,
            "has_more": len(notifications) > PAGE_SIZE
        }
    )


@router.get("/notifications/settings")
async def notification_settings_page(
    request: Request,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
    templates = Depends(get_templates)
):
    """알림 설정 페이지"""
    setting = notif_crud.get_notification_setting(session, current_user.id)

    return templates.TemplateResponse(
        request,
        "notifications/settings.html",
        {"setting": setting}
    )
