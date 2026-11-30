# 단가표 기준일. 요금은 자주 바뀌므로 쓰기 전에 아래 공식 가격 페이지를 확인하세요.
# OpenAI:    https://developers.openai.com/api/docs/pricing
# Anthropic: https://platform.claude.com/docs/en/about-claude/pricing
# Google:    https://aistudio.google.com/docs/pricing
PRICES_AS_OF = "2026-11-30"

# 모델: (입력 단가, 출력 단가), 단위는 USD / 1M 토큰
# 표준 요금이고 프롬프트가 짧을 때의 값입니다
PRICES: dict[str, tuple[float, float]] = {
    "gpt-6.2-sol": (2.00, 10.00),  # 입력 272K 토큰 초과 시 입력 2배, 출력 1.5배
    "gpt-6-luna": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),  # 프롬프트 100K 토큰 초과 시 (0.50, 2.50)
    "gemini-3.8-flash": (0.75, 3.75),  # 2027-01-01부터 (1.50, 7.50)
    "gemini-3.5-flash-lite": (0.30, 2.50),
    "gemini-4-hydrogen": (1.50, 7.50),
}


def calc_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    """비용 계산 (USD). 단가표에 없는 모델이면 ValueError"""
    if model not in PRICES:
        raise ValueError(f"단가를 모르는 모델입니다: {model}")

    input_price, output_price = PRICES[model]

    return (input_tokens * input_price + output_tokens * output_price) / 1_000_000
