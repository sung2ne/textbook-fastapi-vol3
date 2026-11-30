import uuid
from datetime import datetime

def generate_order_number() -> str:
    """주문번호 생성: 날짜(8자) + 하이픈 + UUID 앞 8자리(대문자)"""
    date_part = datetime.now().strftime("%Y%m%d")
    unique_part = uuid.uuid4().hex[:8].upper()
    return f"{date_part}-{unique_part}"
