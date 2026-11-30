import asyncio
from types import SimpleNamespace

from sqlmodel import Session

from app.database import engine
from app.models import OrderStatus
from app.redis import close_redis
from app.services.order_notification import order_notification


async def test_order_notification():
    order = SimpleNamespace(
        id=12345,
        user_id=1,
        order_number="20261130-A1B2C3D4",
        status=OrderStatus.SHIPPING
    )

    with Session(engine) as session:
        notification = await order_notification.on_status_changed(session, order)

    await close_redis()
    print("알림 발송 완료:", notification.id, notification.link)


asyncio.run(test_order_notification())
