import asyncio
import logging

from app.config import settings
from app.services.ai.cost_tracker import cost_tracker
from app.services.ai.cache import ai_cache
from app.services.ai.base import AIProvider, AIResponse
from app.services.ai.providers.claude_provider import ClaudeProvider
from app.services.ai.providers.gemini_provider import GeminiProvider
from app.services.ai.providers.openai_provider import OpenAIProvider

logger = logging.getLogger(__name__)

# 공급자 이름은 이 세 가지뿐입니다 (Settings의 AI_DEFAULT_PROVIDER와 같음)
PROVIDER_NAMES = ("openai", "claude", "gemini")


class AIService:
    """통합 AI 서비스"""

    def __init__(self):
        self.providers: dict[str, AIProvider] = {}
        self._init_providers()

    def _init_providers(self):
        """키가 설정된 Provider만 등록"""
        if settings.OPENAI_API_KEY:
            self.providers["openai"] = OpenAIProvider()

        if settings.ANTHROPIC_API_KEY:
            self.providers["claude"] = ClaudeProvider()

        if settings.GOOGLE_API_KEY:
            self.providers["gemini"] = GeminiProvider()

    def get_provider(self, name: str | None = None) -> AIProvider:
        """Provider 가져오기"""
        provider_name = name or settings.AI_DEFAULT_PROVIDER

        if provider_name not in self.providers:
            raise ValueError(f"Provider '{provider_name}'이(가) 설정되지 않았습니다.")

        return self.providers[provider_name]

    async def chat(
        self,
        messages: list[dict],
        provider: str | None = None,
        **kwargs
    ) -> AIResponse:
        """채팅"""
        selected = self.get_provider(provider)
        await cost_tracker.check_budget()
        response = await selected.chat(messages, **kwargs)
        await cost_tracker.track(response)

        return response

    async def stream(
        self,
        messages: list[dict],
        provider: str | None = None,
        **kwargs
    ):
        """스트리밍"""
        await cost_tracker.check_budget()
        selected = self.get_provider(provider)

        async for chunk in selected.stream(messages, **kwargs):
            yield chunk

    async def chat_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        provider: str | None = None,
        **kwargs
    ) -> dict:
        """도구 사용 채팅 (세 Provider 모두 같은 모양의 결과)"""
        await cost_tracker.check_budget()
        selected = self.get_provider(provider)

        return await selected.chat_with_tools(messages, tools, **kwargs)

    async def answer_tool_result(
        self,
        messages: list[dict],
        tools: list[dict],
        call: dict,
        result: str,
        provider: str | None = None,
        **kwargs
    ) -> AIResponse:
        """도구 실행 결과를 돌려주고 최종 답을 받기. provider는 chat_with_tools와 같아야 합니다."""
        await cost_tracker.check_budget()
        selected = self.get_provider(provider)
        response = await selected.answer_tool_result(messages, tools, call, result, **kwargs)
        await cost_tracker.track(response)

        return response

    async def chat_with_fallback(
        self,
        messages: list[dict],
        providers: list[str] | None = None,
        **kwargs
    ) -> AIResponse:
        """Fallback이 있는 채팅"""
        # 기본 순서: 기본 공급자를 먼저, 나머지는 그 뒤
        first = settings.AI_DEFAULT_PROVIDER
        provider_list = providers or (
            [first] + [n for n in PROVIDER_NAMES if n != first]
        )

        last_error = None
        for provider_name in provider_list:
            if provider_name not in self.providers:
                continue

            try:
                return await self.chat(messages, provider=provider_name, **kwargs)
            except Exception as e:
                # 키나 요청 내용이 로그에 남지 않도록 오류 종류만 기록합니다
                logger.warning("%s 실패: %s", provider_name, type(e).__name__)
                last_error = e
                continue

        raise last_error or ValueError("사용할 수 있는 Provider가 없습니다.")

    async def chat_with_cache(
        self,
        messages: list[dict],
        provider: str | None = None,
        use_cache: bool = False,
        **kwargs
    ) -> AIResponse:
        """캐시가 적용된 채팅 (캐시할 호출에서만 use_cache=True로 켭니다)"""
        selected = self.get_provider(provider)
        model = kwargs.get("model") or selected.model_name(kwargs.get("small", False))
        system = kwargs.get("system")
        max_tokens = kwargs.get("max_tokens", 1000)

        # 캐시 확인
        if use_cache:
            cached = await ai_cache.get(messages, system, model, max_tokens)
            if cached:
                return AIResponse(
                    content=cached,
                    model=model,
                    provider=selected.name,
                    usage={"input_tokens": 0, "output_tokens": 0, "cached": True}
                )

        # AI 호출
        response = await self.chat(messages, provider=provider, **kwargs)

        # 캐시 저장
        if use_cache:
            await ai_cache.set(messages, system, model, max_tokens, response.content)

        return response

    async def batch_process(
        self,
        items: list[str],
        prompt_template: str,
        provider: str = "gemini",
        concurrency: int = 5
    ) -> list[str]:
        """배치 처리 (저가 모델 사용)"""
        semaphore = asyncio.Semaphore(concurrency)

        async def process_one(item: str) -> str:
            async with semaphore:
                messages = [{"role": "user", "content": prompt_template.replace("{item}", item)}]
                response = await self.chat(
                    messages, provider=provider, small=True, max_tokens=300
                )
                return response.content

        results = await asyncio.gather(*[process_one(item) for item in items])
        return list(results)


# 전역 인스턴스
ai_service = AIService()
