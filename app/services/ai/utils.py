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
