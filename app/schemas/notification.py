from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from app.models.notification import NotificationType
from typing import Literal


class NotificationCreate(BaseModel):
    """알림 생성"""
    user_id: int
    type: NotificationType
    title: str
    message: str
    link: str | None = None
    reference_id: int | None = None


class NotificationResponse(BaseModel):
    """알림 응답"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    type: NotificationType
    title: str
    message: str
    link: str | None
    reference_id: int | None
    is_read: bool
    created_at: datetime


class NotificationList(BaseModel):
    """알림 목록"""
    notifications: list[NotificationResponse]
    total: int          # 조건에 맞는 전체 알림 수 (이 페이지의 개수가 아님)
    unread_count: int


class NotificationSettingUpdate(BaseModel):
    """알림 설정 업데이트 (보낸 항목만 바뀝니다)"""
    email_enabled: bool | None = None
    push_enabled: bool | None = None
    sms_enabled: bool | None = None
    order_notifications: bool | None = None
    marketing_notifications: bool | None = None
    chat_notifications: bool | None = None
    quiet_hours_start: int | None = Field(default=None, ge=0, le=23)
    quiet_hours_end: int | None = Field(default=None, ge=0, le=23)


class DeviceRegister(BaseModel):
    """FCM 토큰 등록 요청"""
    fcm_token: str = Field(min_length=1, max_length=500)
    device_type: Literal["web", "android", "ios"] = "web"
