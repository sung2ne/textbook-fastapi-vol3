from app.services.ai import ai_service
from app.services.chatbot.context import ConversationContext
from app.services.chatbot.prompts import build_personalized_system_prompt


class ResponseGenerator:
    """응답 생성기"""

    async def generate(
        self,
        message: str,
        context: ConversationContext
    ) -> str:
        """응답 생성"""
        system = build_personalized_system_prompt(context)

        # 이전 대화(최근 10개)에 현재 메시지를 이어 붙인다
        messages = context.get_messages_for_ai(limit=10)
        messages.append({"role": "user", "content": message})

        # provider를 넘기지 않으면 AI_DEFAULT_PROVIDER의 공급자를 쓴다
        response = await ai_service.chat(
            messages=messages,
            system=system,
            max_tokens=800
        )

        return response.content
