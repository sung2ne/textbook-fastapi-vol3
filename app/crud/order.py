from datetime import datetime
from sqlmodel import Session, select
from sqlalchemy.orm import selectinload
from app.models import Order, OrderItem, OrderStatus, Payment
from app.models import Order, OrderStatus
from sqlmodel import Session, update
from app.models import Order, OrderStatus, PaymentStatus, Product
from sqlmodel import func

def create_order(
    session: Session,
    user_id: int,
    order_number: str,
    total_price: int,
    shipping_fee: int,
    recipient: str,
    phone: str,
    zipcode: str,
    address1: str,
    address2: str | None,
    memo: str | None,
    cart_items: list
) -> Order:
    """주문 생성"""
    # 주문 생성
    order = Order(
        order_number=order_number,
        user_id=user_id,
        total_price=total_price,
        shipping_fee=shipping_fee,
        final_price=total_price + shipping_fee,
        recipient=recipient,
        phone=phone,
        zipcode=zipcode,
        address1=address1,
        address2=address2,
        memo=memo
    )
    session.add(order)
    session.flush()  # INSERT 실행 → order.id 생성 (트랜잭션은 아직 열려 있음)

    # 주문 상품 생성
    for item in cart_items:
        order_item = OrderItem(
            order_id=order.id,
            product_id=item.product_id,
            product_name=item.product.name,
            product_price=item.product.price,
            quantity=item.quantity,
            subtotal=item.subtotal
        )
        session.add(order_item)

    # 결제 정보 생성
    payment = Payment(
        order_id=order.id,
        amount=order.final_price
    )
    session.add(payment)

    # 커밋은 호출한 쪽에서 한 번만 한다
    session.flush()
    return order

def get_order(session: Session, order_id: int) -> Order | None:
    """주문 조회"""
    statement = select(Order).options(
        selectinload(Order.items),
        selectinload(Order.payment)
    ).where(Order.id == order_id)
    return session.exec(statement).first()

def get_order_by_number(session: Session, order_number: str) -> Order | None:
    """주문번호로 조회"""
    statement = select(Order).options(
        selectinload(Order.items),
        selectinload(Order.payment)
    ).where(Order.order_number == order_number)
    return session.exec(statement).first()

def get_user_orders(
    session: Session,
    user_id: int,
    skip: int = 0,
    limit: int = 20
) -> list[Order]:
    """회원 주문 목록"""
    statement = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.user_id == user_id)
        .order_by(Order.created_at.desc())
        .offset(skip)
        .limit(limit)
    )
    return session.exec(statement).all()

def update_order_status(
    session: Session,
    order: Order,
    status: OrderStatus
) -> Order:
    """주문 상태 변경"""
    order.status = status

    # 상태별 시간 기록
    now = datetime.now()
    if status == OrderStatus.PAID:
        order.paid_at = now
    elif status == OrderStatus.SHIPPING:
        order.shipped_at = now
    elif status == OrderStatus.DELIVERED:
        order.delivered_at = now
    elif status == OrderStatus.CANCELLED:
        order.cancelled_at = now

    session.add(order)
    session.commit()
    session.refresh(order)
    return order

def cancel_order(session: Session, order: Order) -> Order:
    """주문 취소"""
    # 상태가 CANCELLED가 아닐 때만 바꾸는 조건부 UPDATE. 한 행을 바꾼 요청만 재고를 복구함
    # (두 번 눌러도, 두 요청이 동시에 들어와도 재고는 한 번만 복구)
    result = session.exec(
        update(Order)
        .where(Order.id == order.id, Order.status != OrderStatus.CANCELLED)
        .values(status=OrderStatus.CANCELLED, cancelled_at=datetime.now())
    )
    if result.rowcount != 1:
        session.rollback()
        return order

    # 재고 복구 (차감과 같은 이유로 UPDATE 한 번으로 더함)
    for item in order.items:
        session.exec(
            update(Product)
            .where(Product.id == item.product_id)
            .values(stock=Product.stock + item.quantity)
        )

    # 결제 대기 중인 결제 행도 함께 취소
    if order.payment and order.payment.status == PaymentStatus.PENDING:
        order.payment.status = PaymentStatus.CANCELLED
        session.add(order.payment)

    # 상태·재고·결제 행을 한 번에 커밋
    session.commit()
    session.refresh(order)
    return order

def get_all_orders(
    session: Session,
    status: OrderStatus | None = None,
    skip: int = 0,
    limit: int = 20
) -> list[Order]:
    """전체 주문 목록"""
    statement = (
        select(Order)
        .options(selectinload(Order.items))
        .order_by(Order.created_at.desc())
    )

    if status:
        statement = statement.where(Order.status == status)

    statement = statement.offset(skip).limit(limit)
    return session.exec(statement).all()

def count_orders(
    session: Session,
    status: OrderStatus | None = None
) -> int:
    """주문 수"""
    statement = select(func.count(Order.id))
    if status:
        statement = statement.where(Order.status == status)
    return session.exec(statement).one()
