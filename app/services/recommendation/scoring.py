def scale_scores(items: list[tuple[int, float]]) -> dict[int, float]:
    """목록의 1등 점수를 1로 맞춰 0~1 범위로 만듭니다."""
    if not items:
        return {}

    top = max(score for _, score in items)
    if top <= 0:
        return {}

    return {pid: score / top for pid, score in items}


def merge_scores(
    parts: list[tuple[list[tuple[int, float]], float]],
    top_k: int
) -> list[tuple[int, float]]:
    """(점수 목록, 가중치) 여러 개를 척도를 맞춘 뒤 가중 합산합니다."""
    combined: dict[int, float] = {}

    for items, weight in parts:
        for pid, score in scale_scores(items).items():
            combined[pid] = combined.get(pid, 0.0) + score * weight

    ranked = sorted(combined.items(), key=lambda x: (-x[1], x[0]))
    return ranked[:top_k]
