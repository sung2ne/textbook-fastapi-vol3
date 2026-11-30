from pathlib import Path

from fastapi.templating import Jinja2Templates

from app.config import settings
from datetime import datetime
from markupsafe import Markup, escape
from fastapi import Request
from app.services.content_generation.seo_meta import product_json_ld, published_seo

BASE_DIR = Path(__file__).resolve().parent
TEMPLATES_DIR = BASE_DIR / "templates"

templates = Jinja2Templates(directory=TEMPLATES_DIR)

# 요청과 상관없는 값은 모든 템플릿에서 쓸 수 있게 전역으로 등록
templates.env.globals["site_name"] = settings.SITE_NAME
templates.env.globals["product_json_ld"] = product_json_ld
templates.env.globals["published_seo"] = published_seo

def format_price(value: int) -> str:
    """가격 포맷 (1000 -> 1,000원)"""
    return f"{value:,}원"

def format_datetime(value: datetime, format: str = "%Y-%m-%d %H:%M") -> str:
    """날짜 포맷"""
    if value is None:
        return ""
    return value.strftime(format)

def format_date(value: datetime) -> str:
    """날짜만"""
    return format_datetime(value, "%Y-%m-%d")

# 템플릿에 필터 등록
templates.env.filters["format_price"] = format_price
templates.env.filters["format_datetime"] = format_datetime
templates.env.filters["format_date"] = format_date

def nl2br(value: str) -> Markup:
    """줄바꿈을 <br>로 변환 (먼저 이스케이프)"""
    return Markup("<br>").join(escape(value).splitlines())

def format_phone(value: str) -> str:
    """전화번호 포맷"""
    if len(value) == 11:
        return f"{value[:3]}-{value[3:7]}-{value[7:]}"
    return value

templates.env.filters["nl2br"] = nl2br
templates.env.filters["format_phone"] = format_phone

def flash(request: Request, message: str, category: str = "info"):
    """플래시 메시지 추가 (category는 success, info, warning, danger)"""
    messages = request.session.get("_messages", [])
    messages.append({"message": message, "category": category})
    request.session["_messages"] = messages

def get_flashed_messages(request: Request) -> list:
    """플래시 메시지 가져오기 (한 번만)"""
    return request.session.pop("_messages", [])

# 템플릿에서 get_flashed_messages(request)를 쓸 수 있게 전역으로 등록
templates.env.globals["get_flashed_messages"] = get_flashed_messages

def status_text(status):
    """주문 상태 한글"""
    texts = {
        "pending": "결제 대기",
        "paid": "결제 완료",
        "preparing": "배송 준비",
        "shipping": "배송 중",
        "delivered": "배송 완료",
        "cancelled": "취소됨"
    }
    return texts.get(status.value if hasattr(status, 'value') else status, status)

def status_badge(status):
    """주문 상태 뱃지 클래스"""
    badges = {
        "pending": "bg-warning text-dark",
        "paid": "bg-success",
        "preparing": "bg-info",
        "shipping": "bg-primary",
        "delivered": "bg-secondary",
        "cancelled": "bg-danger"
    }
    return badges.get(status.value if hasattr(status, 'value') else status, "bg-secondary")

# 필터 등록
templates.env.filters["status_text"] = status_text
templates.env.filters["status_badge"] = status_badge
