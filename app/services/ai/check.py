from app.config import settings


def check_ai_config() -> dict[str, bool]:
    """AI 키가 비어 있는지 확인합니다."""
    status = {
        "openai": bool(settings.OPENAI_API_KEY),
        "claude": bool(settings.ANTHROPIC_API_KEY),
        "gemini": bool(settings.GOOGLE_API_KEY),
    }

    print("=== AI API 설정 상태 ===")
    for provider, configured in status.items():
        icon = "✓" if configured else "✗"
        print(f"{icon} {provider}: {'설정됨' if configured else '미설정'}")

    return status


if __name__ == "__main__":
    check_ai_config()
