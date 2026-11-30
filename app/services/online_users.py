from app.redis import get_redis


def _key(room_id: int) -> str:
    return f"online:room:{room_id}"


async def mark_online(room_id: int, user_id: int, user_name: str):
    """Redis에 온라인 사용자 추가"""
    client = await get_redis()
    await client.hset(_key(room_id), str(user_id), user_name)


async def mark_offline(room_id: int, user_id: int):
    """Redis에서 온라인 사용자 제거"""
    client = await get_redis()
    await client.hdel(_key(room_id), str(user_id))


async def get_all_room_users(room_id: int) -> list[dict]:
    """전체 서버의 온라인 사용자 (Redis 기반)"""
    client = await get_redis()
    users = await client.hgetall(_key(room_id))
    return [
        {"user_id": int(user_id), "user_name": name}
        for user_id, name in users.items()
    ]
