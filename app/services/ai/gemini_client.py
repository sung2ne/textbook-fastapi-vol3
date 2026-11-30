from google import genai
from google.genai import types
from google.genai import errors
from app.config import settings


class GeminiClient:
    """Gemini API 클라이언트"""

    def __init__(self):
        self.client = genai.Client(api_key=settings.GOOGLE_API_KEY)
        self.default_model = settings.AI_MODEL_GEMINI

    def _config(
        self,
        system: str | None,
        max_tokens: int,
        **extra
    ) -> types.GenerateContentConfig:
        """생성 설정. 생각은 low로 두어 출력 토큰을 아낍니다."""
        return types.GenerateContentConfig(
            system_instruction=system,
            max_output_tokens=max_tokens,
            thinking_config=types.ThinkingConfig(thinking_level="low"),
            **extra
        )

    def _convert_messages(self, messages: list[dict]) -> list[types.Content]:
        """OpenAI/Claude 형식을 Gemini 형식으로 변환"""
        contents = []

        for msg in messages:
            # system은 system_instruction으로 따로 보내므로 건너뜀
            if msg["role"] == "system":
                continue

            # Gemini는 user/model 사용
            role = "user" if msg["role"] == "user" else "model"

            contents.append(
                types.Content(role=role, parts=[types.Part(text=msg["content"])])
            )

        return contents

    async def chat(
        self,
        messages: list[dict],
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = 1000
    ) -> str:
        """채팅 완성"""
        response = await self.client.aio.models.generate_content(
            model=model or self.default_model,
            contents=self._convert_messages(messages),
            config=self._config(system, max_tokens)
        )

        # 생각에 토큰을 다 쓰면 text가 비어 있을 수 있습니다
        return response.text or ""

    async def stream(
        self,
        messages: list[dict],
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = 1000
    ):
        """스트리밍 채팅"""
        stream = await self.client.aio.models.generate_content_stream(
            model=model or self.default_model,
            contents=self._convert_messages(messages),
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
        max_tokens: int = 1000
    ) -> dict:
        """도구 사용이 포함된 채팅"""
        # 도구 정의 변환
        declarations = [
            types.FunctionDeclaration(
                name=tool["name"],
                description=tool["description"],
                parameters_json_schema=tool["parameters"]
            )
            for tool in tools
        ]

        response = await self.client.aio.models.generate_content(
            model=model or self.default_model,
            contents=self._convert_messages(messages),
            config=self._config(
                system, max_tokens,
                tools=[types.Tool(function_declarations=declarations)]
            )
        )

        # 함수 호출 확인
        if response.function_calls:
            call = response.function_calls[0]
            return {
                "type": "function_call",
                "function_name": call.name,
                "arguments": dict(call.args or {})
            }

        return {"type": "text", "content": response.text or ""}

    async def chat_json(
        self,
        messages: list[dict],
        system: str | None = None,
        model: str | None = None,
        max_tokens: int = 1000
    ) -> dict:
        """JSON 형식으로 응답"""
        response = await self.client.aio.models.generate_content(
            model=model or self.default_model,
            contents=self._convert_messages(messages),
            config=self._config(
                system, max_tokens,
                response_mime_type="application/json"
            )
        )

        import json
        return json.loads(response.text)

    async def analyze_image(
        self,
        image_bytes: bytes,
        media_type: str,
        prompt: str,
        max_tokens: int = 1000
    ) -> str:
        """이미지 분석 (media_type은 image/jpeg, image/png 등)"""
        response = await self.client.aio.models.generate_content(
            model=self.default_model,
            contents=[
                types.Part.from_bytes(data=image_bytes, mime_type=media_type),
                prompt
            ],
            config=self._config(None, max_tokens)
        )

        description = response.text or ""
        return description

    async def chat_safe(
        self,
        messages: list[dict],
        **kwargs
    ) -> str | None:
        """안전한 채팅"""
        try:
            return await self.chat(messages, **kwargs)

        except errors.ClientError as e:
            if e.code == 429:
                print("Rate Limit 초과")
            else:
                print(f"요청 오류: {e.code}")
            return None

        except errors.APIError as e:
            print(f"Gemini 오류: {e.code}")
            return None


gemini_client = GeminiClient()
