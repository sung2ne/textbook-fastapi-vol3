class Channels:
    """Redis 채널 이름 생성기"""

    @staticmethod
    def chat_room(room_id: int) -> str:
        """채팅방 메시지 채널"""
        return f"chat:room:{room_id}"

    @staticmethod
    def user_notification(user_id: int) -> str:
        """사용자 알림 채널"""
        return f"notification:{user_id}"
