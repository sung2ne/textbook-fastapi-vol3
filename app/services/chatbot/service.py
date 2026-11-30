import time
from collections.abc import AsyncGenerator, Awaitable, Callable
from dataclasses import dataclass, field

from app.services.chatbot.context import (
    ContextManager, ConversationContext, enrich_context_with_user_info
)
from app.services.chatbot.intent import Intent, IntentClassifier
from app.services.chatbot.response import ResponseGenerator
from app.services.chatbot.tools import ToolExecutor
from app.services.chatbot.logger import chat_logger

# 도구를 실행하는 동안 화면에 보여 줄 안내를 보내는 함수
StatusCallback = Callable[[str], Awaitable[None]]


@dataclass
class ChatResponse:
    """챗봇 응답"""
    content: str
    intent: Intent | None = None
    tool_used: str | None = None
    tool_result: dict | None = None


@dataclass
class Prepared:
    """응답을 만들기 전 단계(컨텍스트, 의도, 도구)의 결과"""
    context: ConversationContext
    intent: Intent | None = None
    direct_reply: str | None = None   # 모델을 거치지 않고 바로 줄 답(되묻기, 취소 확인 결과)
    tool_name: str | None = None
    tool_result: dict | None = None
    started_at: float = field(default_factory=time.monotonic)  # 응답 시간 측정용 (Ch 06)


class ChatBotService:
    """AI 챗봇 서비스"""

    def __init__(self):
        self.intent_classifier = IntentClassifier()
        self.context_manager = ContextManager()
        self.tool_executor = ToolExecutor()
        self.response_generator = ResponseGenerator()

    async def _prepare(
        self,
        user_id: int,
        message: str,
        session_id: str | None,
        on_status: StatusCallback | None = None
    ) -> Prepared:
        """chat()과 stream_chat()이 함께 쓰는 준비 단계"""

        # 1. 컨텍스트 로드 (고객 이름과 최근 주문을 함께 채운다)
        context = await self.context_manager.get_context(user_id, session_id)
        enrich_context_with_user_info(context)

        # 2. 고객의 취소 확인을 기다리는 중이면 모델을 거치지 않고 코드가 직접 처리 (Ch 05)
        reply = await self.tool_executor.handle_pending(user_id, message)
        if reply is not None:
            return Prepared(context, direct_reply=reply)

        # 3. 의도 분류
        intent = await self.intent_classifier.classify(message, context)

        # 4. 필수 엔티티가 빠졌으면 되묻는다
        question = self.intent_classifier.missing_entity_prompt(intent)
        if question:
            return Prepared(context, intent, direct_reply=question)

        # 5. 도구 실행 (필요한 경우)
        tool_name = None
        tool_result = None
        if intent.requires_tool:
            if on_status:
                await on_status("조회하고 있습니다...")
            tool_name = intent.tool_name
            tool_result = await self.tool_executor.execute(
                tool_name,
                intent.tool_args,
                user_id=user_id
            )

            # 조회에 성공한 주문번호는 기억해 두었다가 "그 주문 취소해줘" 같은 후속 질문에 쓴다
            order_number = intent.tool_args.get("order_number")
            if order_number and tool_result.get("success"):
                await self.context_manager.update_metadata(
                    user_id, session_id, last_order_number=order_number
                )

        return Prepared(context, intent, tool_name=tool_name, tool_result=tool_result)

    async def chat(
        self,
        user_id: int,
        message: str,
        session_id: str | None = None
    ) -> ChatResponse:
        """챗봇 대화"""
        prepared = await self._prepare(user_id, message, session_id)

        # 6. 응답 생성
        if prepared.direct_reply is not None:
            reply = prepared.direct_reply
        else:
            reply = await self.response_generator.generate(
                message=message,
                intent=prepared.intent,
                context=prepared.context,
                tool_result=prepared.tool_result
            )

        # 7. 대화 저장
        await self._save_turn(user_id, session_id, message, reply, prepared)

        return ChatResponse(
            content=reply,
            intent=prepared.intent,
            tool_used=prepared.tool_name,
            tool_result=prepared.tool_result
        )

    async def stream_chat(
        self,
        user_id: int,
        message: str,
        session_id: str | None = None,
        on_status: StatusCallback | None = None
    ) -> AsyncGenerator[str, None]:
        """스트리밍 챗봇 대화"""
        prepared = await self._prepare(user_id, message, session_id, on_status)

        # 6. 응답 생성 (조각이 만들어지는 대로 내보낸다)
        reply = ""
        try:
            if prepared.direct_reply is not None:
                reply = prepared.direct_reply
                yield reply
            else:
                async for chunk in self.response_generator.stream(
                    message=message,
                    intent=prepared.intent,
                    context=prepared.context,
                    tool_result=prepared.tool_result
                ):
                    reply += chunk
                    yield chunk
        finally:
            # 7. 대화 저장 (스트림이 끊기거나 취소되어도 지금까지 만든 답은 남긴다)
            await self._save_turn(user_id, session_id, message, reply, prepared)

    async def _save_turn(
        self,
        user_id: int,
        session_id: str | None,
        message: str,
        reply: str,
        prepared: Prepared
    ):
        """한 차례의 대화(고객 메시지와 답)를 이력에 저장"""
        if not reply:
            return

        await self.context_manager.add_message(
            user_id=user_id,
            session_id=session_id,
            role="user",
            content=message,
            metadata={"intent": prepared.intent.type.value} if prepared.intent else None
        )
        await self.context_manager.add_message(
            user_id=user_id,
            session_id=session_id,
            role="assistant",
            content=reply
        )
        # (Ch 06) 대화 로그를 남기는 자리
        await chat_logger.log(
            user_id=user_id,
            session_id=session_id or "",
            user_message=message,
            bot_response=reply,
            intent_type=prepared.intent.type.value if prepared.intent else None,
            tool_used=prepared.tool_name,
            response_time_ms=int((time.monotonic() - prepared.started_at) * 1000)
        )


# 전역 인스턴스
chatbot_service = ChatBotService()
