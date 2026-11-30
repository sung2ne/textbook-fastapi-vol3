import hashlib
from dataclasses import dataclass


@dataclass
class Variant:
    name: str
    config: dict
    weight: float = 0.5


class ABTest:
    """A/B 테스트"""

    def __init__(self):
        self.experiments: dict[str, list[Variant]] = {}

    def add_experiment(
        self,
        name: str,
        variants: list[Variant]
    ):
        """실험 추가"""
        self.experiments[name] = variants

    def get_variant(self, experiment_name: str, user_id: int) -> Variant | None:
        """사용자별 변형 선택 (같은 사용자는 늘 같은 변형)"""
        variants = self.experiments.get(experiment_name, [])
        if not variants:
            return None

        # 실험 이름과 사용자 번호를 해시해 0 이상 1 미만의 값으로 바꾸고, 가중치 구간에 대응시킨다
        digest = hashlib.sha256(f"{experiment_name}:{user_id}".encode()).hexdigest()
        total = sum(v.weight for v in variants)
        point = (int(digest, 16) % 10000) / 10000 * total

        upper = 0.0
        for variant in variants:
            upper += variant.weight
            if point < upper:
                return variant

        return variants[-1]


# 프롬프트 A/B 테스트 예시
ab_test = ABTest()
ab_test.add_experiment(
    "system_prompt",
    [
        Variant(
            name="formal",
            config={"tone": "formal", "emoji": False}
        ),
        Variant(
            name="friendly",
            config={"tone": "friendly", "emoji": True}
        )
    ]
)
