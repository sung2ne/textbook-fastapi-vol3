import asyncio
from app.services.ai.openai_client import openai_client

async def test_openai():
    messages = [
        {"role": "system", "content": "당신은 친절한 쇼핑몰 상담원입니다."},
        {"role": "user", "content": "배송 언제 와요?"}
    ]

    # 전체 응답
    response = await openai_client.chat(messages)
    print(response)

    # 스트리밍
    async for chunk in openai_client.stream(messages):
        print(chunk, end="", flush=True)

asyncio.run(test_openai())
