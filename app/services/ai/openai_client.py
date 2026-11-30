from openai import AsyncOpenAI
from openai import APIError, AuthenticationError, RateLimitError
from app.config import settings


class OpenAIClient:
    """OpenAI API 클라이언트"""

    def __init__(self):
        self.client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)
        self.default_model = settings.AI_MODEL_OPENAI_SMALL

    async def chat(
        self,
        messages: list[dict],
        model: str | None = None,
        max_tokens: int = 1000,
        reasoning_effort: str = "none"
    ) -> str:
        """채팅 완성"""
        response = await self.client.chat.completions.create(
            model=model or self.default_model,
            messages=messages,
            max_completion_tokens=max_tokens,
            reasoning_effort=reasoning_effort
        )

        return response.choices[0].message.content or ""

    async def stream(
        self,
        messages: list[dict],
        model: str | None = None,
        max_tokens: int = 1000,
        reasoning_effort: str = "none"
    ):
        """스트리밍 채팅"""
        stream = await self.client.chat.completions.create(
            model=model or self.default_model,
            messages=messages,
            max_completion_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            stream=True
        )

        async for chunk in stream:
            # 응답이 아직 오지 않은 chunk는 choices가 비어 있을 수 있습니다
            if chunk.choices and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content

    async def chat_with_functions(
        self,
        messages: list[dict],
        functions: list[dict],
        model: str | None = None,
        max_tokens: int = 1000
    ) -> dict:
        """함수 호출이 포함된 채팅"""
        response = await self.client.chat.completions.create(
            model=model or self.default_model,
            messages=messages,
            tools=[{"type": "function", "function": f} for f in functions],
            tool_choice="auto",
            parallel_tool_calls=False,
            max_completion_tokens=max_tokens,
            reasoning_effort="none"
        )

        message = response.choices[0].message

        # 함수 호출이 있으면
        if message.tool_calls:
            return {
                "type": "function_call",
                "function_name": message.tool_calls[0].function.name,
                "arguments": message.tool_calls[0].function.arguments
            }

        return {"type": "text", "content": message.content or ""}

    async def chat_json(
        self,
        messages: list[dict],
        model: str | None = None,
        max_tokens: int = 1000
    ) -> dict:
        """JSON 형식으로 응답"""
        response = await self.client.chat.completions.create(
            model=model or self.default_model,
            messages=messages,
            response_format={"type": "json_object"},
            max_completion_tokens=max_tokens,
            reasoning_effort="none"
        )

        import json
        return json.loads(response.choices[0].message.content)

    async def analyze_image(
        self,
        image_url: str,
        prompt: str,
        max_tokens: int = 1000
    ) -> str:
        """이미지 분석"""
        response = await self.client.chat.completions.create(
            model=self.default_model,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": image_url}}
                    ]
                }
            ],
            max_completion_tokens=max_tokens,
            reasoning_effort="none"
        )

        description = response.choices[0].message.content or ""
        return description

    async def chat_safe(
        self,
        messages: list[dict],
        **kwargs
    ) -> str | None:
        """안전한 채팅 (에러 처리 포함)"""
        try:
            return await self.chat(messages, **kwargs)

        except AuthenticationError:
            print("API 키 오류")
            return None

        except RateLimitError:
            print("Rate Limit 초과 - 잠시 후 다시 시도")
            return None

        except APIError as e:
            print(f"API 오류: {type(e).__name__}")
            return None


openai_client = OpenAIClient()
