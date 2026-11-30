from google import genai
from google.genai import types

from app.config import settings
from app.services.ai.base import AIProvider, AIResponse, split_system
from app.services.ai.utils import require_text, to_gemini_tools


class GeminiProvider(AIProvider):
    """Gemini Provider"""

    def __init__(self):
        self.client = genai.Client(api_key=settings.GOOGLE_API_KEY)

    @property
    def name(self) -> str:
        return "gemini"

    def model_name(self, small: bool = False) -> str:
        return settings.AI_MODEL_GEMINI_SMALL if small else settings.AI_MODEL_GEMINI

    def _contents(self, messages: list[dict]) -> list[types.Content]:
        # Gemini는 user/model 역할을 씁니다. system은 system_instruction으로 따로 보냅니다
        return [
            types.Content(
                role="user" if m["role"] == "user" else "model",
                parts=[types.Part(text=m["content"])]
            )
            for m in messages
            if m["role"] != "system"
        ]

    def _config(
        self,
        system: str | None,
        max_tokens: int,
        tools: list[dict] | None = None
    ) -> types.GenerateContentConfig:
        return types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=max_tokens,
            thinking_config=types.ThinkingConfig(thinking_level="low"),
            tools=to_gemini_tools(tools) if tools else None
        )

    def _to_response(self, response, model_name: str) -> AIResponse:
        reason = response.candidates[0].finish_reason if response.candidates else None
        content = require_text(response.text, reason)
        usage = response.usage_metadata

        return AIResponse(
            content=content,
            model=model_name,
            provider=self.name,
            usage={
                "input_tokens": (usage.prompt_token_count or 0) if usage else 0,
                # 생각에 쓴 토큰도 출력으로 청구되므로 더합니다
                "output_tokens": (
                    (usage.candidates_token_count or 0)
                    + (usage.thoughts_token_count or 0)
                ) if usage else 0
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
        system, rest = split_system(messages, system)
        response = await self.client.aio.models.generate_content(
            model=model_name,
            contents=self._contents(rest),
            config=self._config(system, max_tokens)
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
        system, rest = split_system(messages, system)
        stream = await self.client.aio.models.generate_content_stream(
            model=model_name,
            contents=self._contents(rest),
            config=self._config(system, max_tokens)
        )

        async for chunk in stream:
            if chunk.text:
                yield chunk.text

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
        system, rest = split_system(messages, system)
        response = await self.client.aio.models.generate_content(
            model=model_name,
            contents=self._contents(rest),
            config=self._config(system, max_tokens, tools)
        )

        if response.function_calls:
            call = response.function_calls[0]
            return {
                "type": "tool_call",
                "name": call.name,
                "arguments": dict(call.args or {}),
                "call_id": call.id or call.name,
                "raw": response.candidates[0].content  # function_call을 담은 model 턴
            }

        reason = response.candidates[0].finish_reason if response.candidates else None
        return {"type": "text", "content": require_text(response.text, reason)}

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
        system, rest = split_system(messages, system)
        contents = self._contents(rest) + [
            # 받은 model 턴을 그대로(thought signature 포함) 돌려줍니다
            call["raw"],
            types.Content(
                role="user",
                parts=[types.Part.from_function_response(
                    name=call["name"],
                    response={"result": result}
                )]
            )
        ]
        response = await self.client.aio.models.generate_content(
            model=model_name,
            contents=contents,
            config=self._config(system, max_tokens, tools)
        )

        return self._to_response(response, model_name)
