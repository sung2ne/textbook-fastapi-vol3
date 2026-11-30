from sqlmodel import Session
from app.models import Cart

class CartValidationError(Exception):
    def __init__(self, errors: list[str]):
        # 화면에 그대로 보일 오류 메시지(문자열) 목록
        self.errors = errors
        super().__init__(", ".join(errors))

def validate_cart(session: Session, cart: Cart) -> None:
    """장바구니 유효성 검증"""
    errors = []

    for item in cart.items:
        product = item.product
        # 수량 확인
        if item.quantity < 1:
            errors.append(f"'{product.name}'의 수량이 올바르지 않습니다.")
            continue

        # 판매 중단 확인
        if not product.is_active:
            errors.append(f"'{product.name}' 상품이 판매 중지되었습니다.")
        # 품절 확인
        elif product.stock <= 0:
            errors.append(f"'{product.name}'이 품절되었습니다.")
        # 재고 부족 확인
        elif product.stock < item.quantity:
            errors.append(
                f"'{product.name}' 재고가 부족합니다. "
                f"(요청: {item.quantity}개, 재고: {product.stock}개)"
            )

    if errors:
        raise CartValidationError(errors)
