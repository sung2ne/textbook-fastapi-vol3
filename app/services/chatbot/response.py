from app.services.ai import ai_service
from app.services.chatbot.context import ConversationContext
from app.services.chatbot.prompts import build_personalized_system_prompt
import json
from collections.abc import AsyncGenerator
from app.services.ai.guard import wrap_untrusted
from app.services.chatbot.intent import Intent
from app.services.chatbot.prompts import TOOL_RESULT_PROMPT, build_personalized_system_prompt


class ResponseGenerator:
    """응답 생성기"""

    def _build_system(
        self,
        intent: Intent | None,
        context: ConversationContext,
        tool_result: dict | None
    ) -> str:
        """시스템 프롬프트 구성 (고객 정보, 의도, 조회 결과)"""
        system = build_personalized_system_prompt(context)

        if intent and intent.type.value != "general_chat":
            system += f"\n\n## 이번 문의\n분류된 의도: {intent.type.value}"

        if tool_result:
            result_text = json.dumps(tool_result, ensure_ascii=False, indent=2)
            system += "\n\n" + TOOL_RESULT_PROMPT
            system += "\n" + wrap_untrusted("시스템 조회 결과", result_text)

        return system

    def _build_messages(self, message: str, context: ConversationContext) -> list[dict]:
        """메시지 목록 구성: 이전 대화 + 고객이 보낸 그대로의 현재 메시지"""
        messages = context.get_messages_for_ai(limit=10)
        messages.append({"role": "user", "content": message})
        return messages

    async def generate(
        self,
        message: str,
        intent: Intent | None,
        context: ConversationContext,
        tool_result: dict | None = None
    ) -> str:
        """응답 생성 (일반)"""
        response = await ai_service.chat(
            messages=self._build_messages(message, context),
            system=self._build_system(intent, context, tool_result),
            max_tokens=800
        )
        return response.content

    async def stream(
        self,
        message: str,
        intent: Intent | None,
        context: ConversationContext,
        tool_result: dict | None = None
    ) -> AsyncGenerator[str, None]:
        """스트리밍 응답 생성"""
        async for chunk in ai_service.stream(
            messages=self._build_messages(message, context),
            system=self._build_system(intent, context, tool_result),
            max_tokens=800
        ):
            yield chunk
