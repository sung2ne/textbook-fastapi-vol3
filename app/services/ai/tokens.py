import tiktoken

from app.services.ai.pricing import calc_cost


def count_tokens(text: str) -> int:
    """토큰 수 어림 계산 (o200k_base 기준. 서비스마다 실제 값은 다릅니다)"""
    encoding = tiktoken.get_encoding("o200k_base")
    return len(encoding.encode(text))


def estimate_cost(input_text: str, output_text: str, model: str) -> float:
    """비용 추정 (USD)"""
    return calc_cost(model, count_tokens(input_text), count_tokens(output_text))
