import json

from app.config import settings
from app.services.ai import ai_service
from app.services.ai.guard import wrap_untrusted
from app.services.chatbot.context import enrich_context_with_user_info
from app.services.chatbot.prompts import TOOL_RESULT_PROMPT, build_personalized_system_prompt
from app.services.chatbot.service import ChatBotService, ChatResponse, Prepared
from app.services.chatbot.tools import CHATBOT_TOOLS


class ChatBotServiceWithToolUse(ChatBotService):
    """AI가 도구를 직접 고르는 챗봇"""

    async def chat_with_tool_use(
        self,
        user_id: int,
        message: str,
        session_id: str | None = None
    ) -> ChatResponse:
        """AI가 직접 도구 선택. 입력 길이와 하루 호출 횟수는 호출하는 쪽이 먼저 확인한다"""
        context = await self.context_manager.get_context(user_id, session_id)
        enrich_context_with_user_info(context)
        prepared = Prepared(context)

        # 고객의 취소 확인을 기다리는 중이면 코드가 직접 처리한다
        reply = await self.tool_executor.handle_pending(user_id, message)
        if reply is not None:
            await self._save_turn(user_id, session_id, message, reply, prepared)
            return ChatResponse(content=reply)

        provider = settings.AI_DEFAULT_PROVIDER  # 두 호출이 같은 공급자를 쓰게 한다
        system = build_personalized_system_prompt(context) + "\n\n" + TOOL_RESULT_PROMPT

        messages = context.get_messages_for_ai(limit=10)
        messages.append({"role": "user", "content": message})

        # AI에게 도구와 함께 요청
        call = await ai_service.chat_with_tools(
            messages,
            CHATBOT_TOOLS,
            provider=provider,
            system=system,
            max_tokens=800
        )

        tool_name = None
        tool_result = None

        if call["type"] == "tool_call":
            # AI가 도구 호출을 선택함. 이름과 인자는 execute()가 검증한 뒤 실행한다
            tool_name = call["name"]
            tool_result = await self.tool_executor.execute(
                tool_name,
                call["arguments"],
                user_id=user_id
            )

            # 도구 결과와 함께 같은 공급자로 다시 호출 (조회 결과는 외부 글이므로 감싼다)
            final = await ai_service.answer_tool_result(
                messages,
                CHATBOT_TOOLS,
                call,
                wrap_untrusted("시스템 조회 결과", json.dumps(tool_result, ensure_ascii=False)),
                provider=provider,
                system=system,
                max_tokens=800
            )
            reply = final.content
        else:
            # 도구 없이 직접 응답
            reply = call["content"]

        await self._save_turn(user_id, session_id, message, reply, prepared)

        return ChatResponse(
            content=reply,
            tool_used=tool_name,
            tool_result=tool_result
        )
