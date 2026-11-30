from pydantic import BaseModel, Field

MAX_ITEM_QUANTITY = 99  # 한 상품의 최대 수량 (이 책이 정한 예시 값이며 특별한 근거는 없습니다)

class AddToCartRequest(BaseModel):
    """장바구니 담기 요청"""
    product_id: int
    quantity: int = Field(default=1, ge=1, le=MAX_ITEM_QUANTITY)

class UpdateCartItemRequest(BaseModel):
    """수량 변경 요청 (0이면 삭제)"""
    quantity: int = Field(ge=0, le=MAX_ITEM_QUANTITY)

class CartItemResponse(BaseModel):
    """장바구니 상품 응답"""
    id: int
    product_id: int
    product_name: str
    product_image: str
    price: int
    quantity: int
    subtotal: int

class CartResponse(BaseModel):
    """장바구니 응답"""
    items: list[CartItemResponse]
    total_price: int
    total_quantity: int
