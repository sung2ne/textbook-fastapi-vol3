import asyncio
from app.config import settings


async def test_openai():
    """OpenAI API 테스트"""
    if not settings.OPENAI_API_KEY:
        print("✗ OpenAI: API 키 미설정")
        return

    from openai import AsyncOpenAI

    client = AsyncOpenAI(api_key=settings.OPENAI_API_KEY)

    try:
        response = await client.chat.completions.create(
            model=settings.AI_MODEL_OPENAI_SMALL,  # 가벼운 모델로 테스트
            messages=[{"role": "user", "content": "Hi"}],
            max_completion_tokens=1024,  # 추론에 쓴 토큰도 이 한도에 들어갑니다
        )
        print(f"✓ OpenAI: {response.choices[0].message.content}")
    except Exception as e:
        print(f"✗ OpenAI: {type(e).__name__}")  # 키가 로그에 남지 않도록 메시지는 찍지 않습니다


async def test_anthropic():
    """Anthropic API 테스트"""
    if not settings.ANTHROPIC_API_KEY:
        print("✗ Anthropic: API 키 미설정")
        return

    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(api_key=settings.ANTHROPIC_API_KEY)

    try:
        response = await client.messages.create(
            model=settings.AI_MODEL_CLAUDE_SMALL,  # 가벼운 모델로 테스트
            max_tokens=1024,  # 생각에 쓴 토큰도 이 한도에 들어갑니다
            output_config={"effort": "low"},  # 생각을 줄여 빠르고 싸게
            messages=[{"role": "user", "content": "Hi"}],
        )
        # 응답의 첫 블록이 항상 텍스트는 아니므로 텍스트 블록만 모읍니다
        text = "".join(b.text for b in response.content if b.type == "text")
        print(f"✓ Anthropic: {text}")
    except Exception as e:
        print(f"✗ Anthropic: {type(e).__name__}")


async def test_gemini():
    """Gemini API 테스트"""
    if not settings.GOOGLE_API_KEY:
        print("✗ Gemini: API 키 미설정")
        return

    from google import genai

    client = genai.Client(api_key=settings.GOOGLE_API_KEY)

    try:
        response = await client.aio.models.generate_content(
            model=settings.AI_MODEL_GEMINI_SMALL,  # 가벼운 모델로 테스트
            contents="Hi",
        )
        print(f"✓ Gemini: {(response.text or '')[:50]}...")
    except Exception as e:
        print(f"✗ Gemini: {type(e).__name__}")


async def main():
    print("=== AI API 연결 테스트 ===\n")
    await test_openai()
    await test_anthropic()
    await test_gemini()


if __name__ == "__main__":
    asyncio.run(main())
