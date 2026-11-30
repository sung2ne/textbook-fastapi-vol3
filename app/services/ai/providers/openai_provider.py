import json

from openai import AsyncOpenAI

from app.config import settings
from app.services.ai.base import AIProvider, AIResponse, split_system
from app.services.ai.utils import AIResponseError, require_text, to_openai_tools


class OpenAIProvider(AIProvider):
    """OpenAI Provider"""

    def __init__(self):
        self.client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

    @property
    def name(self) -> str:
        return "openai"

    def model_name(self, small: bool = False) -> str:
        return settings.AI_MODEL_OPENAI_SMALL if small else settings.AI_MODEL_OPENAI

    @staticmethod
    def _effort(small: bool) -> str:
        """저가 모델(gpt-6-luna)은 none, 기본 모델(gpt-6.2-sol)은 none을 거절하므로 low"""
        return "none" if small else "low"

    def _full_messages(self, messages: list[dict], system: str | None) -> list[dict]:
        # OpenAI는 system을 messages 맨 앞에 둡니다
        system, rest = split_system(messages, system)
        full = [{"role": "system", "content": system}] if system else []

        return full + rest

    async def _create(
        self,
        full_messages: list[dict],
        model_name: str,
        effort: str,
        max_tokens: int,
        tools: list[dict] | None = None,
        stream: bool = False
    ):
        params = {
            "model": model_name,
            "messages": full_messages,
            "max_completion_tokens": max_tokens,
            "reasoning_effort": effort,
        }
        if tools:
            params.update(
                tools=to_openai_tools(tools),
                tool_choice="auto",
                parallel_tool_calls=False
            )
        if stream:
            params["stream"] = True

        return await self.client.chat.completions.create(**params)

    def _to_response(self, response, model_name: str) -> AIResponse:
        choice = response.choices[0]
        content = require_text(choice.message.content, choice.finish_reason)

        return AIResponse(
            content=content,
            model=model_name,
            provider=self.name,
            usage={
                "input_tokens": response.usage.prompt_tokens,
                "output_tokens": response.usage.completion_tokens
            }
        )

    async def chat(
        self,
        messages: list[dict],
        system: str | None = None,
        model: str | None = None,
        small: bool = False,
        max_tokens: int = 1000
    ) -> AIResponse:
        model_name = model or self.model_name(small)
        response = await self._create(
            self._full_messages(messages, system),
            model_name, self._effort(small), max_tokens
        )

        return self._to_response(response, model_name)

    async def stream(
        self,
        messages: list[dict],
        system: str | None = None,
        model: str | None = None,
        small: bool = False,
        max_tokens: int = 1000
    ):
        model_name = model or self.model_name(small)
        stream = await self._create(
            self._full_messages(messages, system),
            model_name, self._effort(small), max_tokens, stream=True
        )

        async for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    async def chat_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        system: str | None = None,
        model: str | None = None,
        small: bool = True,
        max_tokens: int = 1000
    ) -> dict:
        """gpt-6-luna는 Chat Completions의 함수 호출을 reasoning_effort가 none일 때만 지원하므로
        small의 기본값이 True이고 none을 보냅니다. (기본 모델 gpt-6.2-sol은 none을 거절합니다)"""
        model_name = model or self.model_name(small)
        response = await self._create(
            self._full_messages(messages, system),
            model_name, "none", max_tokens, tools=tools
        )
        choice = response.choices[0]
        message = choice.message

        if not message.tool_calls:
            return {
                "type": "text",
                "content": require_text(message.content, choice.finish_reason)
            }

        call = message.tool_calls[0]
        try:
            arguments = json.loads(call.function.arguments)
        except ValueError:
            raise AIResponseError("도구 인자가 올바른 JSON이 아닙니다.")
        if not isinstance(arguments, dict):
            raise AIResponseError("도구 인자가 객체가 아닙니다.")

        return {
            "type": "tool_call",
            "name": call.function.name,
            "arguments": arguments,
            "call_id": call.id,
            "raw": {
                "role": "assistant",
                "content": message.content,
                "tool_calls": [{
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.function.name,
                        "arguments": call.function.arguments
                    }
                }]
            }
        }

    async def answer_tool_result(
        self,
        messages: list[dict],
        tools: list[dict],
        call: dict,
        result: str,
        system: str | None = None,
        model: str | None = None,
        small: bool = True,
        max_tokens: int = 1000
    ) -> AIResponse:
        model_name = model or self.model_name(small)
        full_messages = self._full_messages(messages, system) + [
            call["raw"],  # tool_calls를 담은 assistant 메시지
            {"role": "tool", "tool_call_id": call["call_id"], "content": result}
        ]
        response = await self._create(
            full_messages, model_name, "none", max_tokens, tools=tools
        )

        return self._to_response(response, model_name)
