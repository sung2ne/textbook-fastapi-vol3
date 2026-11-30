from fastapi import APIRouter, Depends, Request, Form
from fastapi.responses import RedirectResponse
from pydantic import ValidationError
from sqlmodel import Session

from app.database import get_session
from app.dependencies import get_templates, get_current_admin_user
from app.crud import category as category_crud
from app.models import CategoryCreate, CategoryUpdate
from app.services.validation import form_errors

router = APIRouter(prefix="/admin/categories", tags=["admin-categories"])

MESSAGES = {
    "name": "이름은 50자 이하로 입력하세요",
    "slug": "슬러그는 50자 이하로 입력하세요",
}

@router.get("")
async def category_list(
    request: Request,
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    admin = Depends(get_current_admin_user)
):
    """카테고리 목록"""
    categories = category_crud.get_categories(session, active_only=False)
    return templates.TemplateResponse(
        request,
        "admin/categories/list.html",
        {"categories": categories}
    )

@router.get("/new")
async def category_new(
    request: Request,
    templates = Depends(get_templates),
    admin = Depends(get_current_admin_user)
):
    """카테고리 등록 폼"""
    return templates.TemplateResponse(
        request,
        "admin/categories/form.html",
        {"category": None, "form": {}, "errors": {}}
    )

@router.post("/new")
async def category_create(
    request: Request,
    name: str = Form(...),
    slug: str = Form(...),
    description: str = Form(""),
    sort_order: int = Form(0),
    is_active: bool = Form(False),
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    admin = Depends(get_current_admin_user)
):
    """카테고리 등록"""
    form = {
        "name": name,
        "slug": slug,
        "description": description,
        "sort_order": sort_order,
        "is_active": is_active,
    }
    errors = {}

    try:
        category_in = CategoryCreate(**form)
    except ValidationError as e:
        errors = form_errors(e, MESSAGES)
    else:
        # 중복 확인
        if category_crud.get_category_by_slug(session, slug):
            errors["slug"] = "이미 사용 중인 슬러그입니다"

    if errors:
        return templates.TemplateResponse(
            request,
            "admin/categories/form.html",
            {"category": None, "form": form, "errors": errors}
        )

    category_crud.create_category(session, category_in)

    return RedirectResponse(url="/admin/categories", status_code=303)

@router.get("/{category_id}/edit")
async def category_edit(
    request: Request,
    category_id: int,
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    admin = Depends(get_current_admin_user)
):
    """카테고리 수정 폼"""
    category = category_crud.get_category(session, category_id)
    if not category:
        return RedirectResponse(url="/admin/categories", status_code=303)

    return templates.TemplateResponse(
        request,
        "admin/categories/form.html",
        {"category": category, "form": category, "errors": {}}
    )

@router.post("/{category_id}/edit")
async def category_update(
    request: Request,
    category_id: int,
    name: str = Form(...),
    slug: str = Form(...),
    description: str = Form(""),
    sort_order: int = Form(0),
    is_active: bool = Form(False),
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    admin = Depends(get_current_admin_user)
):
    """카테고리 수정"""
    category = category_crud.get_category(session, category_id)
    if not category:
        return RedirectResponse(url="/admin/categories", status_code=303)

    form = {
        "name": name,
        "slug": slug,
        "description": description,
        "sort_order": sort_order,
        "is_active": is_active,
    }
    errors = {}

    try:
        category_in = CategoryUpdate(**form)
    except ValidationError as e:
        errors = form_errors(e, MESSAGES)
    else:
        # 다른 카테고리가 같은 슬러그를 쓰고 있으면 거절
        existing = category_crud.get_category_by_slug(session, slug)
        if existing and existing.id != category_id:
            errors["slug"] = "이미 사용 중인 슬러그입니다"

    if errors:
        return templates.TemplateResponse(
            request,
            "admin/categories/form.html",
            {"category": category, "form": form, "errors": errors}
        )

    category_crud.update_category(session, category, category_in)

    return RedirectResponse(url="/admin/categories", status_code=303)

@router.post("/{category_id}/delete")
async def category_delete(
    category_id: int,
    session: Session = Depends(get_session),
    admin = Depends(get_current_admin_user)
):
    """카테고리 삭제"""
    category = category_crud.get_category(session, category_id)
    if category:
        category_crud.delete_category(session, category)
    return RedirectResponse(url="/admin/categories", status_code=303)
