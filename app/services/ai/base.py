from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import AsyncGenerator


@dataclass
class AIResponse:
    """통합 응답 형식"""
    content: str
    model: str  # 요청한 모델 이름
    provider: str  # openai, claude, gemini
    # input_tokens, output_tokens (캐시에서 온 응답이면 cached도)
    usage: dict = field(default_factory=dict)


def split_system(
    messages: list[dict],
    system: str | None
) -> tuple[str | None, list[dict]]:
    """messages 안의 system 메시지를 system 문자열에 합치고, 나머지 메시지를 돌려줍니다."""
    parts = [system] if system else []
    parts.extend(m["content"] for m in messages if m["role"] == "system")
    rest = [m for m in messages if m["role"] != "system"]

    return ("\n\n".join(parts) or None), rest


class AIProvider(ABC):
    """AI Provider 추상 베이스 클래스"""

    @property
    @abstractmethod
    def name(self) -> str:
        """Provider 이름 (openai, claude, gemini)"""
        pass

    @abstractmethod
    def model_name(self, small: bool = False) -> str:
        """설정에서 모델 이름을 가져옵니다. small이 참이면 저가 모델입니다."""
        pass

    @abstractmethod
    async def chat(
        self,
        messages: list[dict],
        system: str | None = None,
        model: str | None = None,
        small: bool = False,
        max_tokens: int = 1000
    ) -> AIResponse:
        """채팅 완성"""
        pass

    @abstractmethod
    async def stream(
        self,
        messages: list[dict],
        system: str | None = None,
        model: str | None = None,
        small: bool = False,
        max_tokens: int = 1000
    ) -> AsyncGenerator[str, None]:
        """스트리밍 채팅"""
        pass

    async def chat_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        system: str | None = None,
        model: str | None = None,
        small: bool = False,
        max_tokens: int = 1000
    ) -> dict:
        """도구 사용 채팅. 모델이 도구를 부르면 tool_call, 아니면 text 딕셔너리를 돌려줍니다."""
        raise NotImplementedError(f"{self.name}은 도구 사용을 지원하지 않습니다.")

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
        """도구 실행 결과(result)를 모델에 돌려주고 최종 답을 받습니다."""
        raise NotImplementedError(f"{self.name}은 도구 사용을 지원하지 않습니다.")
