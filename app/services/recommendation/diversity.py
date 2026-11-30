from app.models import Product
from app.services.recommendation.scoring import scale_scores


class DiversifiedRecommender:
    """다양성 있는 추천"""

    def diversify(
        self,
        recommendations: list[tuple[int, float]],
        products: dict[int, Product],
        diversity_factor: float = 0.3
    ) -> list[tuple[int, float]]:
        """추천 다양화"""
        if not recommendations:
            return []

        # 점수를 0~1로 맞춰서 다양성 점수(0~1)와 같은 척도에서 섞습니다
        scaled = scale_scores(recommendations)
        remaining = [(pid, scaled.get(pid, 0.0)) for pid, _ in recommendations]

        selected = []

        # 첫 번째는 최고 점수
        selected.append(remaining.pop(0))

        while len(selected) < len(recommendations) and remaining:
            best_idx = 0
            best_score = -1

            for i, (pid, score) in enumerate(remaining):
                # 선택된 상품들과의 다양성 점수
                diversity = self._calculate_diversity(
                    pid,
                    [s[0] for s in selected],
                    products
                )

                # 점수 = 원래 점수 + 다양성 보너스
                combined = score * (1 - diversity_factor) + diversity * diversity_factor

                if combined > best_score:
                    best_score = combined
                    best_idx = i

            selected.append(remaining.pop(best_idx))

        return selected

    def _calculate_diversity(
        self,
        product_id: int,
        selected_ids: list[int],
        products: dict[int, Product]
    ) -> float:
        """다양성 점수 계산"""
        if not selected_ids:
            return 1.0

        product = products.get(product_id)
        if not product:
            return 0.5

        diversity_scores = []

        for sid in selected_ids:
            selected = products.get(sid)
            if not selected:
                continue

            # 카테고리가 다르면 다양성 증가
            if product.category_id != selected.category_id:
                diversity_scores.append(1.0)
            # 가격대가 다르면
            elif abs(product.price - selected.price) > product.price * 0.3:
                diversity_scores.append(0.5)
            else:
                diversity_scores.append(0.2)

        return sum(diversity_scores) / len(diversity_scores) if diversity_scores else 0.5
