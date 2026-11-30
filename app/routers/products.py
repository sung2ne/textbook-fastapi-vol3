from fastapi import APIRouter, Depends, Request, Query
from sqlmodel import Session

from app.database import get_session
from app.dependencies import get_templates
from app.crud import product as product_crud, category as category_crud
from app.models.recommendation import ActionType
from app.services.recommendation.collector import behavior_collector

router = APIRouter(tags=["products"])

@router.get("/products")
async def product_list(
    request: Request,
    category: str | None = None,
    q: str | None = None,
    page: int = Query(1, ge=1),
    session: Session = Depends(get_session),
    templates = Depends(get_templates)
):
    """상품 목록"""
    per_page = 12
    skip = (page - 1) * per_page

    # 카테고리 필터
    category_id = None
    selected_category = None
    if category:
        selected_category = category_crud.get_category_by_slug(session, category)
        if selected_category:
            category_id = selected_category.id

    # 검색 또는 목록
    if q:
        products = product_crud.search_products(
            session, q, category_id=category_id, skip=skip, limit=per_page
        )
        total = product_crud.count_search_products(session, q, category_id=category_id)
    else:
        products = product_crud.get_products(
            session,
            category_id=category_id,
            skip=skip,
            limit=per_page
        )
        total = product_crud.count_products(session, category_id=category_id)

    categories = category_crud.get_categories(session)
    total_pages = (total + per_page - 1) // per_page

    return templates.TemplateResponse(
        request,
        "products/list.html",
        {
            "products": products,
            "categories": categories,
            "selected_category": selected_category,
            "query": q,
            "page": page,
            "total_pages": total_pages,
            "total": total
        }
    )

@router.get("/products/{slug}")
async def product_detail(
    request: Request,
    slug: str,
    session: Session = Depends(get_session),
    templates = Depends(get_templates)
):
    """상품 상세"""
    product = product_crud.get_product_by_slug(session, slug)
    if not product or not product.is_active:
        return templates.TemplateResponse(
            request,
            "errors/404.html",
            status_code=404
        )

    # 관련 상품 (같은 카테고리)
    related_products = []
    if product.category_id:
        related_products = product_crud.get_products(
            session,
            category_id=product.category_id,
            limit=4
        )
        related_products = [p for p in related_products if p.id != product.id][:4]

    # 로그인한 사용자의 상품 조회를 추천 데이터로 기록합니다
    if templates.user:
        behavior_collector.track(templates.user.id, product.id, ActionType.VIEW)

    return templates.TemplateResponse(
        request,
        "products/detail.html",
        {
            "product": product,
            "related_products": related_products
        }
    )
