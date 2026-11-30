from anthropic import AsyncAnthropic

from app.config import settings
from app.services.ai.base import AIProvider, AIResponse, split_system
from app.services.ai.utils import claude_text, to_claude_tools


class ClaudeProvider(AIProvider):
    """Claude Provider"""

    def __init__(self):
        self.client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)

    @property
    def name(self) -> str:
        return "claude"

    def model_name(self, small: bool = False) -> str:
        return settings.AI_MODEL_CLAUDE_SMALL if small else settings.AI_MODEL_CLAUDE

    def _params(
        self,
        messages: list[dict],
        system: str | None,
        model_name: str,
        max_tokens: int,
        tools: list[dict] | None = None
    ) -> dict:
        # Claude는 system을 별도 파라미터로 받습니다. messages 안의 system은 합쳐서 꺼냅니다
        system, rest = split_system(messages, system)
        params = {
            "model": model_name,
            "messages": rest,
            "max_tokens": max_tokens,
            "output_config": {"effort": "low"},
        }
        if system:
            params["system"] = system
        if tools:
            params["tools"] = to_claude_tools(tools)
            params["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}

        return params

    def _to_response(self, response, model_name: str) -> AIResponse:
        return AIResponse(
            content=claude_text(response),
            model=model_name,
            provider=self.name,
            usage={
                "input_tokens": response.usage.input_tokens,
                "output_tokens": response.usage.output_tokens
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
        response = await self.client.messages.create(
            **self._params(messages, system, model_name, max_tokens)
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

        async with self.client.messages.stream(
            **self._params(messages, system, model_name, max_tokens)
        ) as stream:
            async for text in stream.text_stream:
                yield text

    async def chat_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        system: str | None = None,
        model: str | None = None,
        small: bool = False,
        max_tokens: int = 1000
    ) -> dict:
        model_name = model or self.model_name(small)
        response = await self.client.messages.create(
            **self._params(messages, system, model_name, max_tokens, tools)
        )

        for block in response.content:
            if block.type == "tool_use":
                return {
                    "type": "tool_call",
                    "name": block.name,
                    "arguments": block.input,
                    "call_id": block.id,
                    "raw": response.content  # tool_use를 담은 assistant 턴
                }

        return {"type": "text", "content": claude_text(response)}

    async def answer_tool_result(
        self,
        messages: list[dict],
        tools: list[dict],
        call: dict,
        result: str,
        system: str | None = None,
        model: str | None = None,
        small: bool = False,
        max_tokens: int = 1000
    ) -> AIResponse:
        model_name = model or self.model_name(small)
        messages_with_result = messages + [
            # tool_use를 담은 assistant 턴을 먼저, 그 바로 뒤에 tool_result를 보냅니다
            {"role": "assistant", "content": call["raw"]},
            {
                "role": "user",
                "content": [{
                    "type": "tool_result",
                    "tool_use_id": call["call_id"],
                    "content": result
                }]
            }
        ]
        response = await self.client.messages.create(
            **self._params(messages_with_result, system, model_name, max_tokens, tools)
        )

        return self._to_response(response, model_name)
