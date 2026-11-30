from google.genai import types
class AIResponseError(Exception):
    """모델이 글을 내놓지 못했을 때(거절, 토큰 한도 소진 등)"""


def claude_text(response) -> str:
    """Claude 응답에서 텍스트 블록만 이어 붙여 돌려줍니다."""
    if response.stop_reason == "refusal":
        raise AIResponseError("모델이 요청을 거절했습니다.")

    # 생각(thinking) 블록처럼 텍스트가 아닌 블록은 건너뜁니다
    text = "".join(block.text for block in response.content if block.type == "text")
    if not text:
        raise AIResponseError(f"응답에 글이 없습니다 (종료 이유: {response.stop_reason})")

    return text


def require_text(text: str | None, finish_reason) -> str:
    """응답 글이 비어 있으면 예외를 던집니다. 추론에 토큰을 다 써서 끝나는 경우도 여기에 걸립니다."""
    if not text:
        raise AIResponseError(f"응답에 글이 없습니다 (종료 이유: {finish_reason})")

    return text


def to_openai_tools(tools: list[dict]) -> list[dict]:
    """OpenAI 형식으로 변환"""
    return [{"type": "function", "function": t} for t in tools]


def to_claude_tools(tools: list[dict]) -> list[dict]:
    """Claude 형식으로 변환"""
    return [
        {
            "name": t["name"],
            "description": t["description"],
            "input_schema": t["parameters"]
        }
        for t in tools
    ]


def to_gemini_tools(tools: list[dict]) -> list[types.Tool]:
    """Gemini 형식으로 변환. JSON Schema는 parameters_json_schema에 그대로 넣습니다."""
    declarations = [
        types.FunctionDeclaration(
            name=t["name"],
            description=t["description"],
            parameters_json_schema=t["parameters"]
        )
        for t in tools
    ]

    return [types.Tool(function_declarations=declarations)]
