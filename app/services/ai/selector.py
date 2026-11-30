class ModelSelector:
    """작업별 최적 모델 선택"""

    @staticmethod
    def select_model(task_type: str) -> tuple[str, bool]:
        """(provider, small) 반환. small이 참이면 저가 모델"""
        models = {
            # 단순 분류, 추출
            "classification": ("claude", True),
            "extraction": ("claude", True),

            # 일반 대화
            "chat": ("openai", True),
            "customer_support": ("claude", False),

            # 복잡한 분석
            "analysis": ("claude", False),
            "code_generation": ("claude", False),

            # 콘텐츠 생성
            "content_generation": ("gemini", True),
            "translation": ("gemini", True),
        }

        return models.get(task_type, ("openai", True))
