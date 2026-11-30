import asyncio
from app.services.ai.claude_client import claude_client

async def test_claude():
    system = "당신은 친절한 쇼핑몰 상담원입니다."
    messages = [
        {"role": "user", "content": "배송 언제 와요?"}
    ]

    # 전체 응답
    response = await claude_client.chat(messages, system=system)
    print(response)

    # 스트리밍
    async for chunk in claude_client.stream(messages, system=system):
        print(chunk, end="", flush=True)

asyncio.run(test_claude())
