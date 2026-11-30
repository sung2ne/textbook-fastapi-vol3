from datetime import datetime
from enum import Enum
from sqlmodel import SQLModel, Field


class NotificationType(str, Enum):
    """알림 유형"""
    # 주문 관련
    ORDER_PLACED = "order_placed"           # 주문 접수
    ORDER_PAID = "order_paid"               # 결제 확인
    ORDER_PREPARING = "order_preparing"     # 배송 준비
    ORDER_SHIPPING = "order_shipping"       # 배송 시작
    ORDER_DELIVERED = "order_delivered"     # 배송 완료
    ORDER_CANCELLED = "order_cancelled"     # 주문 취소

    # 상품 관련
    PRODUCT_RESTOCK = "product_restock"     # 재입고 알림
    PRICE_DROP = "price_drop"               # 가격 인하

    # 쿠폰/이벤트
    COUPON_ISSUED = "coupon_issued"         # 쿠폰 발급
    COUPON_EXPIRING = "coupon_expiring"     # 쿠폰 만료 임박

    # 채팅
    CHAT_MESSAGE = "chat_message"           # 새 채팅 메시지
    CHAT_ASSIGNED = "chat_assigned"         # 상담원 배정

    # 리뷰
    REVIEW_REQUEST = "review_request"       # 리뷰 작성 요청
    REVIEW_REPLY = "review_reply"           # 리뷰 답글

    # 시스템
    SYSTEM_NOTICE = "system_notice"         # 시스템 공지


class Notification(SQLModel, table=True):
    """알림 모델"""
    __tablename__ = "notifications"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)

    # 알림 내용
    type: NotificationType
    title: str = Field(max_length=200)
    message: str = Field(max_length=500)

    # 연결 정보 (클릭 시 이동할 곳)
    link: str | None = Field(default=None, max_length=500)
    reference_id: int | None = Field(default=None)  # 관련 객체 ID (주문ID, 상품ID 등)

    # 상태
    is_read: bool = Field(default=False)
    read_at: datetime | None = Field(default=None)

    # 타임스탬프
    created_at: datetime = Field(default_factory=datetime.now)


class NotificationSetting(SQLModel, table=True):
    """알림 설정 (사용자별)"""
    __tablename__ = "notification_settings"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", unique=True)

    # 채널별 활성화
    email_enabled: bool = Field(default=True)
    push_enabled: bool = Field(default=True)
    sms_enabled: bool = Field(default=False)

    # 유형별 활성화
    order_notifications: bool = Field(default=True)
    marketing_notifications: bool = Field(default=True)
    chat_notifications: bool = Field(default=True)

    # 방해 금지 시간
    quiet_hours_start: int | None = Field(default=None)  # 0-23
    quiet_hours_end: int | None = Field(default=None)    # 0-23


class UserDevice(SQLModel, table=True):
    """사용자 디바이스 (FCM 토큰 저장)"""
    __tablename__ = "user_devices"

    id: int | None = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    fcm_token: str = Field(unique=True, max_length=500)
    device_type: str = Field(default="web", max_length=20)  # web, android, ios
    created_at: datetime = Field(default_factory=datetime.now)
    last_used_at: datetime = Field(default_factory=datetime.now)
