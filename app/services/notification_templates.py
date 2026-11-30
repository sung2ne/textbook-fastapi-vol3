from app.models.notification import NotificationType


NOTIFICATION_TEMPLATES = {
    NotificationType.ORDER_PLACED: {
        "title": "주문이 접수되었습니다",
        "message": "주문번호 {order_number} 주문이 접수되었습니다. 결제를 완료해 주세요.",
        "link": "/orders/{order_number}"
    },
    NotificationType.ORDER_PAID: {
        "title": "결제가 확인되었습니다",
        "message": "주문번호 {order_number} 결제가 완료되었습니다.",
        "link": "/orders/{order_number}"
    },
    NotificationType.ORDER_PREPARING: {
        "title": "배송을 준비하고 있습니다",
        "message": "주문번호 {order_number} 상품을 준비하고 있습니다.",
        "link": "/orders/{order_number}"
    },
    NotificationType.ORDER_SHIPPING: {
        "title": "배송이 시작되었습니다",
        "message": "주문번호 {order_number} 상품이 발송되었습니다.",
        "link": "/orders/{order_number}"
    },
    NotificationType.ORDER_DELIVERED: {
        "title": "배송이 완료되었습니다",
        "message": "주문번호 {order_number} 상품이 배송 완료되었습니다.",
        "link": "/orders/{order_number}"
    },
    NotificationType.ORDER_CANCELLED: {
        "title": "주문이 취소되었습니다",
        "message": "주문번호 {order_number} 주문이 취소되었습니다.",
        "link": "/orders/{order_number}"
    },
    NotificationType.PRODUCT_RESTOCK: {
        "title": "재입고 알림",
        "message": "관심 상품 '{product_name}'이(가) 재입고되었습니다.",
        "link": "/products/{slug}"
    },
    NotificationType.PRICE_DROP: {
        "title": "가격이 내려갔습니다",
        "message": "'{product_name}' 상품의 가격이 내려갔습니다.",
        "link": "/products/{slug}"
    },
    NotificationType.COUPON_ISSUED: {
        "title": "새 쿠폰이 발급되었습니다",
        "message": "{coupon_name} 쿠폰이 발급되었습니다. {discount} 할인!"
    },
    NotificationType.COUPON_EXPIRING: {
        "title": "쿠폰 만료 임박",
        "message": "'{coupon_name}' 쿠폰이 {days}일 후 만료됩니다."
    },
    NotificationType.CHAT_MESSAGE: {
        "title": "새 메시지가 도착했습니다",
        "message": "{sender_name}: {preview}"
    },
    NotificationType.CHAT_ASSIGNED: {
        "title": "상담원이 배정되었습니다",
        "message": "{agent_name} 상담원이 연결되었습니다."
    },
    NotificationType.REVIEW_REQUEST: {
        "title": "리뷰를 작성해주세요",
        "message": "'{product_name}' 상품은 어떠셨나요? 리뷰를 남겨주세요."
    },
    NotificationType.REVIEW_REPLY: {
        "title": "리뷰에 답글이 달렸습니다",
        "message": "'{product_name}' 리뷰에 답글이 달렸습니다."
    },
    NotificationType.SYSTEM_NOTICE: {
        "title": "공지사항",
        "message": "{message}"
    }
}


def get_notification_content(
    notification_type: NotificationType,
    **kwargs
) -> dict:
    """템플릿에서 알림 내용 생성"""
    template = NOTIFICATION_TEMPLATES[notification_type]

    # 템플릿에 값을 채운다 (채울 값이 빠지면 KeyError, 호출하는 쪽의 실수)
    message = template["message"].format(**kwargs)
    link = template["link"].format(**kwargs) if template.get("link") else None

    # 열 길이(제목 200자, 메시지 500자)를 넘으면 DB가 거절하므로 자른다
    return {
        "title": template["title"][:200],
        "message": message[:500],
        "link": link
    }
