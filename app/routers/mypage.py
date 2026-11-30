from fastapi import APIRouter, Depends, Request, Form
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from app.database import get_session
from app.dependencies import get_templates, get_current_user
from app.models import User, UserUpdate
from app.crud import user as user_crud
from app.services.utils import normalize_phone
from fastapi import Depends, Request, Form
from app.models import User
from app.services.password import verify_password, hash_password, validate_password, PasswordError

router = APIRouter(prefix="/mypage", tags=["mypage"])

@router.get("")
async def mypage(
    request: Request,
    message: str | None = None,
    templates = Depends(get_templates),
    user: User = Depends(get_current_user)
):
    """마이페이지"""
    messages = {"password_changed": "비밀번호가 변경되었습니다."}
    return templates.TemplateResponse(
        request,
        "mypage/index.html",
        {"user": user, "message": messages.get(message)}
    )

@router.get("/edit")
async def edit_profile_form(
    request: Request,
    templates = Depends(get_templates),
    user: User = Depends(get_current_user)
):
    """회원정보 수정 폼"""
    return templates.TemplateResponse(
        request,
        "mypage/edit.html",
        {"user": user, "errors": {}}
    )

@router.post("/edit")
async def edit_profile(
    request: Request,
    name: str = Form(...),
    phone: str = Form(""),
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    user: User = Depends(get_current_user)
):
    """회원정보 수정"""
    name = name.strip()
    phone = phone.strip()

    # User는 테이블 모델이라 길이를 검증하지 않으므로 여기서 직접 확인
    errors = {}
    if not name or len(name) > 100:
        errors["name"] = "이름은 1자 이상 100자 이하로 입력하세요"
    if len(phone) > 20:
        errors["phone"] = "연락처는 20자 이하로 입력하세요"
    if errors:
        return templates.TemplateResponse(
            request,
            "mypage/edit.html",
            {"user": user, "errors": errors, "form": {"name": name, "phone": phone}}
        )

    user.name = name
    user.phone = normalize_phone(phone)
    session.add(user)
    session.commit()

    return RedirectResponse(url="/mypage", status_code=303)

@router.get("/password")
async def change_password_form(
    request: Request,
    templates = Depends(get_templates),
    user: User = Depends(get_current_user)
):
    """비밀번호 변경 폼"""
    return templates.TemplateResponse(
        request,
        "mypage/password.html",
        {"errors": {}}
    )

@router.post("/password")
async def change_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    new_password_confirm: str = Form(...),
    session: Session = Depends(get_session),
    templates = Depends(get_templates),
    user: User = Depends(get_current_user)
):
    """비밀번호 변경"""
    errors = {}

    # 현재 비밀번호 확인
    if not verify_password(current_password, user.hashed_password):
        errors["current_password"] = "현재 비밀번호가 올바르지 않습니다"

    # 새 비밀번호 확인
    if new_password != new_password_confirm:
        errors["new_password_confirm"] = "새 비밀번호가 일치하지 않습니다"

    # 비밀번호 정책
    if not errors:
        try:
            validate_password(new_password)
        except PasswordError as e:
            errors["new_password"] = str(e)

    if errors:
        return templates.TemplateResponse(
            request,
            "mypage/password.html",
            {"errors": errors}
        )

    # 비밀번호 변경
    user.hashed_password = hash_password(new_password)
    session.add(user)
    session.commit()

    return RedirectResponse(url="/mypage?message=password_changed", status_code=303)
