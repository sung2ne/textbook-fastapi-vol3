from fastapi import APIRouter, Depends, Request, Form, Query
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session

from app.database import get_session
from app.dependencies import get_templates, get_current_admin_user
from app.crud import product as product_crud, category as category_crud  # category_crud는 Ch 02에서 구현
from app.models import ProductCreate, ProductUpdate
from app.services.validation import form_errors
from app.templating import flash
from fastapi import APIRouter, Depends, Request, UploadFile, File, HTTPException
from app.dependencies import get_current_admin_user
from app.crud import product as product_crud
from app.models import ProductImage
from app.services.image import save_image, delete_image

router = APIRouter(prefix="/admin/products", tags=["admin-products"])

MESSAGES = {
    "name": "상품명은 200자 이하로 입력하세요",
    "slug": "슬러그는 200자 이하로 입력하세요",
    "price": "가격은 0 이상의 숫자로 입력하세요",
    "original_price": "원래 가격은 0 이상의 숫자로 입력하세요",
    "stock": "재고는 0 이상의 숫자로 입력하세요",
}

@router.get("")
async def product_list(
    request: Request,
    category_id: int | None = None,
    page: int = Query(1, ge=1),
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    admin = Depends(get_current_admin_user)
):
    """상품 목록"""
    per_page = 20
    skip = (page - 1) * per_page

    products = product_crud.get_products(
        session,
        category_id=category_id,
        active_only=False,
        skip=skip,
        limit=per_page
    )
    total = product_crud.count_products(session, category_id=category_id, active_only=False)
    categories = category_crud.get_categories(session, active_only=False)

    return templates.TemplateResponse(
        request,
        "admin/products/list.html",
        {
            "products": products,
            "categories": categories,
            "selected_category": category_id,
            "page": page,
            "total": total,
            "per_page": per_page
        }
    )

@router.get("/new")
async def product_new(
    request: Request,
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    admin = Depends(get_current_admin_user)
):
    """상품 등록 폼"""
    categories = category_crud.get_categories(session)
    return templates.TemplateResponse(
        request,
        "admin/products/form.html",
        {"product": None, "form": {}, "categories": categories, "errors": {}}
    )

@router.post("/new")
async def product_create(
    request: Request,
    name: str = Form(...),
    slug: str = Form(...),
    description: str = Form(""),
    price: int = Form(...),
    original_price: int | None = Form(None),
    stock: int = Form(0),
    category_id: int = Form(...),
    is_active: bool = Form(False),
    is_featured: bool = Form(False),
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    admin = Depends(get_current_admin_user)
):
    """상품 등록"""
    form = {
        "name": name,
        "slug": slug,
        "description": description,
        "price": price,
        "original_price": original_price,
        "stock": stock,
        "category_id": category_id,
        "is_active": is_active,
        "is_featured": is_featured,
    }
    errors = {}

    try:
        product_data = ProductCreate(**form)
    except ValidationError as e:
        errors = form_errors(e, MESSAGES)
    else:
        # 중복 확인
        if product_crud.get_product_by_slug(session, slug):
            errors["slug"] = "이미 사용 중인 슬러그입니다"

    if errors:
        categories = category_crud.get_categories(session)
        return templates.TemplateResponse(
            request,
            "admin/products/form.html",
            {"product": None, "form": form, "categories": categories, "errors": errors}
        )

    product_crud.create_product(session, product_data)

    return RedirectResponse(url="/admin/products", status_code=303)

@router.get("/{product_id}/edit")
async def product_edit(
    request: Request,
    product_id: int,
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    admin = Depends(get_current_admin_user)
):
    """상품 수정 폼"""
    product = product_crud.get_product(session, product_id)
    if not product:
        return RedirectResponse(url="/admin/products", status_code=303)

    categories = category_crud.get_categories(session)
    return templates.TemplateResponse(
        request,
        "admin/products/form.html",
        {"product": product, "form": product, "categories": categories, "errors": {}}
    )

@router.post("/{product_id}/edit")
async def product_update(
    request: Request,
    product_id: int,
    name: str = Form(...),
    slug: str = Form(...),
    description: str = Form(""),
    price: int = Form(...),
    original_price: int | None = Form(None),
    stock: int = Form(0),
    category_id: int = Form(...),
    is_active: bool = Form(False),
    is_featured: bool = Form(False),
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    admin = Depends(get_current_admin_user)
):
    """상품 수정"""
    product = product_crud.get_product(session, product_id)
    if not product:
        return RedirectResponse(url="/admin/products", status_code=303)

    form = {
        "name": name,
        "slug": slug,
        "description": description,
        "price": price,
        "original_price": original_price,
        "stock": stock,
        "category_id": category_id,
        "is_active": is_active,
        "is_featured": is_featured,
    }
    errors = {}

    try:
        product_data = ProductUpdate(**form)
    except ValidationError as e:
        errors = form_errors(e, MESSAGES)
    else:
        # 다른 상품이 같은 슬러그를 쓰고 있으면 거절
        existing = product_crud.get_product_by_slug(session, slug)
        if existing and existing.id != product_id:
            errors["slug"] = "이미 사용 중인 슬러그입니다"

    if errors:
        categories = category_crud.get_categories(session)
        return templates.TemplateResponse(
            request,
            "admin/products/form.html",
            {"product": product, "form": form, "categories": categories, "errors": errors}
        )

    product_crud.update_product(session, product, product_data)

    return RedirectResponse(url="/admin/products", status_code=303)

@router.post("/{product_id}/delete")
async def product_delete(
    request: Request,
    product_id: int,
    session: Session = Depends(get_session),
    admin = Depends(get_current_admin_user)
):
    """상품 삭제"""
    product = product_crud.get_product(session, product_id)
    if product:
        try:
            product_crud.delete_product(session, product)
        except IntegrityError:
            # 다른 테이블(장바구니·주문)이 이 상품을 가리키고 있으면 삭제할 수 없음
            session.rollback()
            flash(request, "주문·장바구니에 쓰인 상품은 삭제할 수 없습니다. 판매 중지를 사용하세요.", "danger")
    return RedirectResponse(url="/admin/products", status_code=303)

@router.post("/{product_id}/images")
async def upload_product_image(
    request: Request,
    product_id: int,
    image: UploadFile = File(...),
    session: Session = Depends(get_session),
    admin = Depends(get_current_admin_user)
):
    """상품 이미지 업로드"""
    product = product_crud.get_product(session, product_id)
    if not product:
        raise HTTPException(404, "상품을 찾을 수 없습니다")

    # 이미지 저장
    url = await save_image(image, folder="products")

    # DB에 저장
    product_image = ProductImage(
        product_id=product_id,
        url=url,
        sort_order=len(product.images)
    )
    session.add(product_image)
    session.commit()

    return RedirectResponse(url=f"/admin/products/{product_id}/edit", status_code=303)

@router.post("/{product_id}/images/{image_id}/delete")
async def delete_product_image(
    product_id: int,
    image_id: int,
    session: Session = Depends(get_session),
    admin = Depends(get_current_admin_user)
):
    """상품 이미지 삭제"""
    image = session.get(ProductImage, image_id)
    if image and image.product_id == product_id:
        delete_image(image.url)
        session.delete(image)
        session.commit()

    return RedirectResponse(url=f"/admin/products/{product_id}/edit", status_code=303)
