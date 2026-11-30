class Channels:
    """채널 이름 생성기"""

    # 채팅
    @staticmethod
    def chat_room(room_id: int) -> str:
        """채팅방 메시지 채널"""
        return f"chat:room:{room_id}"

    # 알림
    @staticmethod
    def user_notification(user_id: int) -> str:
        """사용자 알림 채널"""
        return f"notification:{user_id}"

    # 주문 (주문번호는 2권의 order_number, 예 20261130-A1B2C3D4)
    @staticmethod
    def order_status(order_number: str) -> str:
        """주문 상태 채널"""
        return f"order:status:{order_number}"

    # 전체
    @staticmethod
    def broadcast() -> str:
        """전체 브로드캐스트 채널"""
        return "broadcast:all"

    # 패턴
    @staticmethod
    def all_chat_rooms() -> str:
        """모든 채팅방 패턴"""
        return "chat:room:*"

    @staticmethod
    def all_notifications() -> str:
        """모든 알림 패턴"""
        return "notification:*"
