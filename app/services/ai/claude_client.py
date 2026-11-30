from anthropic import AsyncAnthropic
from anthropic import APIError, AuthenticationError, RateLimitError
from app.config import settings
from app.services.ai.utils import claude_text
from app.services.ai.utils import AIResponseError


class ClaudeClient:
    """Claude API 클라이언트"""

    def __init__(self):
        self.client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)
        self.default_model = settings.AI_MODEL_CLAUDE

    def _params(
        self,
        messages: list[dict],
        system: str | None,
        model: str | None,
        max_tokens: int,
        effort: str
    ) -> dict:
        """create()와 stream()에 공통으로 넘기는 인자"""
        params = {
            "model": model or self.default_model,
            "messages": messages,
            "max_tokens": max_tokens,
            "output_config": {"effort": effort},
        }
        # Claude는 system을 별도 파라미터로 받습니다. 없으면 아예 보내지 않습니다
        if system:
            params["system"] = system
        return params

    async def chat(
        self,
        messages: list[dict],
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = 1000,
        effort: str = "low"
    ) -> str:
        """채팅 완성"""
        response = await self.client.messages.create(
            **self._params(messages, system, model, max_tokens, effort)
        )

        return claude_text(response)

    async def stream(
        self,
        messages: list[dict],
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = 2000,
        effort: str = "low"
    ):
        """스트리밍 채팅"""
        async with self.client.messages.stream(
            **self._params(messages, system, model, max_tokens, effort)
        ) as stream:
            async for text in stream.text_stream:
                yield text

    async def chat_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = 1000,
        effort: str = "low"
    ) -> dict:
        """도구 사용이 포함된 채팅"""
        response = await self.client.messages.create(
            **self._params(messages, system, model, max_tokens, effort),
            tools=tools,
            tool_choice={"type": "auto", "disable_parallel_tool_use": True}
        )

        # 응답 타입 확인
        for block in response.content:
            if block.type == "tool_use":
                return {
                    "type": "tool_use",
                    "tool_name": block.name,
                    "tool_input": block.input,
                    "tool_use_id": block.id,
                    # 도구 결과를 돌려줄 때 이 턴을 그대로 함께 보내야 합니다
                    "assistant_content": response.content
                }

        # 텍스트 응답
        return {"type": "text", "content": claude_text(response)}

    async def process_tool_result(
        self,
        messages: list[dict],
        tools: list[dict],
        tool_call: dict,
        tool_result: str,
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = 1000,
        effort: str = "low"
    ) -> str:
        """도구 실행 결과 처리. tool_call은 chat_with_tools가 돌려준 딕셔너리입니다."""
        messages_with_result = messages + [
            # 도구를 부른 assistant 턴을 그대로 넣어야 tool_use_id가 짝을 이룹니다
            {"role": "assistant", "content": tool_call["assistant_content"]},
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": tool_call["tool_use_id"],
                        "content": tool_result
                    }
                ]
            }
        ]

        response = await self.client.messages.create(
            **self._params(messages_with_result, system, model, max_tokens, effort),
            tools=tools,
            tool_choice={"type": "auto", "disable_parallel_tool_use": True}
        )

        final_text = claude_text(response)
        return final_text

    async def analyze_image(
        self,
        image_base64: str,
        media_type: str,
        prompt: str,
        max_tokens: int = 1000,
        effort: str = "low"
    ) -> str:
        """이미지 분석"""
        messages = [
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {
                            "type": "base64",
                            "media_type": media_type,  # "image/jpeg", "image/png"
                            "data": image_base64
                        }
                    },
                    {
                        "type": "text",
                        "text": prompt
                    }
                ]
            }
        ]

        response = await self.client.messages.create(
            **self._params(messages, None, None, max_tokens, effort)
        )

        description = claude_text(response)
        return description

    async def chat_safe(
        self,
        messages: list[dict],
        **kwargs
    ) -> str | None:
        """안전한 채팅"""
        try:
            return await self.chat(messages, **kwargs)

        except AuthenticationError:
            print("API 키 오류")
            return None

        except RateLimitError:
            print("Rate Limit 초과")
            return None

        except (APIError, AIResponseError) as e:
            print(f"API 오류: {type(e).__name__}")
            return None


claude_client = ClaudeClient()
