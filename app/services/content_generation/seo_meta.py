import json

from sqlmodel import Session, col, select

from app.config import settings
from app.database import engine
from app.models import Product
from app.models.content_generation import ContentStatus, ContentType, GeneratedContent


def product_json_ld(product: Product) -> dict:
    """상품 구조화 데이터(JSON-LD). 가격·재고·이미지는 지금 상품 정보에서 계산합니다."""
    data = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": product.name,
        "description": (product.description or product.name)[:500],
        "offers": {
            "@type": "Offer",
            "price": product.price,
            "priceCurrency": "KRW",
            "availability": (
                "https://schema.org/InStock" if product.stock > 0
                else "https://schema.org/OutOfStock"
            )
        }
    }

    if product.images:
        image = product.main_image
        data["image"] = image if image.startswith("http") else settings.BASE_URL.rstrip("/") + image

    return data


def json_ld_for(product_id: int) -> dict | None:
    """상품 번호로 JSON-LD를 만듭니다. 세션은 바로 닫습니다."""
    with Session(engine) as session:
        product = session.get(Product, product_id)
        return product_json_ld(product) if product else None


def published_seo(product_id: int) -> dict | None:
    """게시된 SEO 글 중 가장 최근 것. 승인·게시하지 않은 초안은 읽지 않습니다."""
    with Session(engine) as session:
        row = session.exec(
            select(GeneratedContent)
            .where(
                GeneratedContent.product_id == product_id,
                GeneratedContent.content_type == ContentType.SEO,
                GeneratedContent.status == ContentStatus.PUBLISHED
            )
            .order_by(col(GeneratedContent.created_at).desc())
        ).first()

        return json.loads(row.content) if row else None


def published_description(product_id: int) -> dict | None:
    """게시된 상품 설명(AI 생성) 중 가장 최근 것. 초안·승인만 된 것은 읽지 않습니다."""
    with Session(engine) as session:
        row = session.exec(
            select(GeneratedContent)
            .where(
                GeneratedContent.product_id == product_id,
                GeneratedContent.content_type == ContentType.DESCRIPTION,
                GeneratedContent.status == ContentStatus.PUBLISHED
            )
            .order_by(col(GeneratedContent.created_at).desc())
        ).first()

        return json.loads(row.content) if row else None
