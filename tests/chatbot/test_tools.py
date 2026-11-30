import uuid
from datetime import datetime
from types import SimpleNamespace

import pytest

from app.models import OrderStatus, PaymentStatus
from app.redis import get_redis
from app.services.chatbot import tools
from app.services.chatbot.tools import CONFIRM_PHRASE, ORDER_NOT_FOUND, ToolExecutor

ORDER = "20261130-3F9A12BC"
USER_ID = 910001  # 다른 데이터와 겹치지 않는 번호


class FakeSession:
    """DB 없이 쓰는 가짜 세션"""

    def __init__(self, engine=None):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def add(self, obj):
        pass


def make_order(user_id=USER_ID, status=OrderStatus.PAID, payment_status=PaymentStatus.COMPLETED):
    return SimpleNamespace(
        order_number=ORDER,
        user_id=user_id,
        status=status,
        final_price=52000,
        shipping_fee=0,
        created_at=datetime(2026, 11, 30, 10, 0),
        items=[SimpleNamespace(product_name="무선 이어폰", quantity=1, product_price=52000)],
        payment=SimpleNamespace(payment_key="pk_test", status=payment_status),
    )


@pytest.fixture
def executor():
    return ToolExecutor()


@pytest.fixture
def world(monkeypatch):
    """주문 한 건이 있는 가짜 세계. 어떤 함수가 불렸는지 기록한다"""
    state = SimpleNamespace(
        order=make_order(), cancel_calls=[], pg_calls=[], notified=[], pg_success=True
    )

    monkeypatch.setattr(tools, "Session", FakeSession)
    monkeypatch.setattr(tools.order_crud, "get_order_by_number", lambda session, number: state.order)

    def cancel_order(session, order):
        state.cancel_calls.append(order.order_number)
        order.status = OrderStatus.CANCELLED
        return order

    async def cancel_payment(payment_key, reason):
        state.pg_calls.append(payment_key)
        if state.pg_success:
            return {"success": True, "data": {}}
        return {"success": False, "error": {"code": "NETWORK_ERROR", "message": "결제 서버 오류"}}

    async def on_status_changed(session, order):
        state.notified.append(order.order_number)

    monkeypatch.setattr(tools.order_crud, "cancel_order", cancel_order)
    monkeypatch.setattr(tools, "cancel_payment", cancel_payment)
    monkeypatch.setattr(tools.order_notification, "on_status_changed", on_status_changed)
    return state


@pytest.mark.asyncio
async def test_get_order_status_success(executor, world):
    result = await executor.execute("get_order_status", {"order_number": ORDER}, user_id=USER_ID)

    assert result["success"] is True
    assert result["data"]["status"] == "paid"
    assert result["data"]["status_label"] == "결제 완료"
    assert result["data"]["cancellable"] is True
    assert result["data"]["items"][0]["name"] == "무선 이어폰"


@pytest.mark.asyncio
async def test_other_users_order_and_missing_order_look_the_same(executor, world):
    """남의 주문과 없는 주문은 같은 문구라서, 주문번호가 존재하는지 알 수 없다"""
    other = await executor.execute("get_order_status", {"order_number": ORDER}, user_id=USER_ID + 1)

    world.order = None
    missing = await executor.execute("get_order_status", {"order_number": ORDER}, user_id=USER_ID)

    assert other["success"] is False and missing["success"] is False
    assert other["error"] == missing["error"] == ORDER_NOT_FOUND


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_name,args", [
    ("drop_database", {}),                                      # 없는 도구
    ("get_order_status", {"order_number": ORDER, "x": "1"}),    # 정의에 없는 인자
    ("get_order_status", {"order_number": 12345}),              # 문자열이 아님
    ("get_order_status", {}),                                   # 필수 인자 없음
    ("search_products", {"keyword": "a" * 201}),                # 너무 긴 값
    ("get_order_status", "not a dict"),                         # 인자가 객체가 아님
])
async def test_invalid_tool_calls_never_reach_tool(executor, world, tool_name, args):
    result = await executor.execute(tool_name, args, user_id=USER_ID)

    assert result["success"] is False
    assert "형식" in result["error"]


@pytest.mark.asyncio
async def test_tool_exception_message_is_not_leaked(executor, monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("SELECT * FROM users WHERE password = 'secret'")

    monkeypatch.setitem(executor.tools, "get_shipping_info", boom)

    result = await executor.execute("get_shipping_info", {}, user_id=USER_ID)

    assert result["success"] is False
    assert "secret" not in result["error"]


@pytest.mark.asyncio
async def test_cancel_request_does_not_cancel(executor, world):
    """취소 도구는 요청만 만든다. 모델이 이 도구를 골라도 주문은 그대로다"""
    result = await executor.execute("cancel_order", {"order_number": ORDER}, user_id=USER_ID)

    assert result["success"] is True
    assert result["data"]["needs_confirmation"] is True
    assert result["data"]["confirm_phrase"] == CONFIRM_PHRASE
    assert world.cancel_calls == [] and world.pg_calls == []
    assert world.order.status == OrderStatus.PAID

    redis = await get_redis()
    assert await redis.get(f"chatbot:pending_cancel:{USER_ID}") == ORDER
    await redis.delete(f"chatbot:pending_cancel:{USER_ID}")


@pytest.mark.asyncio
async def test_confirmed_cancel_runs_the_same_steps_as_vol2(executor, world):
    await executor.execute("cancel_order", {"order_number": ORDER}, user_id=USER_ID)

    reply = await executor.handle_pending(USER_ID, CONFIRM_PHRASE)

    assert world.pg_calls == ["pk_test"]          # PG 취소가 먼저
    assert world.cancel_calls == [ORDER]          # 그다음 주문 취소(재고 복구)
    assert world.notified == [ORDER]              # 알림
    assert "취소되었습니다" in reply
    assert "영업일" not in reply                   # 환불 기간을 약속하지 않는다


@pytest.mark.asyncio
async def test_pg_failure_leaves_order_untouched(executor, world):
    world.pg_success = False
    await executor.execute("cancel_order", {"order_number": ORDER}, user_id=USER_ID)

    reply = await executor.handle_pending(USER_ID, CONFIRM_PHRASE)

    assert world.cancel_calls == []
    assert world.order.status == OrderStatus.PAID
    assert "그대로" in reply


@pytest.mark.asyncio
async def test_pending_is_dropped_by_any_other_message_and_works_once(executor, world):
    await executor.execute("cancel_order", {"order_number": ORDER}, user_id=USER_ID)

    # 확인 문구가 아닌 말을 하면 대기가 사라진다
    assert await executor.handle_pending(USER_ID, "네") is None
    assert await executor.handle_pending(USER_ID, CONFIRM_PHRASE) is None
    assert world.cancel_calls == []

    # 확인 문구를 쳐도 한 번밖에 쓸 수 없다
    await executor.execute("cancel_order", {"order_number": ORDER}, user_id=USER_ID)
    assert await executor.handle_pending(USER_ID, CONFIRM_PHRASE) is not None
    assert await executor.handle_pending(USER_ID, CONFIRM_PHRASE) is None
    assert world.cancel_calls == [ORDER]


@pytest.mark.asyncio
async def test_pending_belongs_to_one_user(executor, world):
    await executor.execute("cancel_order", {"order_number": ORDER}, user_id=USER_ID)

    # 다른 사용자가 확인 문구를 쳐도 아무 일도 일어나지 않는다
    assert await executor.handle_pending(USER_ID + 1, CONFIRM_PHRASE) is None
    assert world.cancel_calls == []

    redis = await get_redis()
    await redis.delete(f"chatbot:pending_cancel:{USER_ID}")


@pytest.mark.asyncio
async def test_cannot_request_cancel_of_shipped_or_others_order(executor, world):
    world.order = make_order(status=OrderStatus.SHIPPING)
    shipped = await executor.execute("cancel_order", {"order_number": ORDER}, user_id=USER_ID)
    assert shipped["success"] is False
    assert "취소할 수 없습니다" in shipped["error"]

    world.order = make_order(user_id=USER_ID + 1)
    others = await executor.execute("cancel_order", {"order_number": ORDER}, user_id=USER_ID)
    assert others["error"] == ORDER_NOT_FOUND

    redis = await get_redis()
    assert await redis.get(f"chatbot:pending_cancel:{USER_ID}") is None
