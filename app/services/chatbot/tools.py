class ToolExecutor:
    """도구 실행기 (자리만 잡은 버전, Ch 05에서 채운다)"""

    async def handle_pending(self, user_id: int, message: str) -> str | None:
        """고객의 확인을 기다리는 작업이 있으면 처리하고 답을 돌려준다"""
        return None

    async def execute(self, tool_name: str, args: dict, user_id: int) -> dict:
        """도구 실행"""
        return {"success": False, "error": "아직 연결된 도구가 없습니다."}
