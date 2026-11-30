from fastapi import APIRouter, Depends, Request, Form
from fastapi.responses import RedirectResponse
from sqlmodel import Session

from app.database import get_session
from app.dependencies import get_templates, get_current_user_optional
from app.models import UserLogin, UserRole
from app.services.auth import authenticate_user, AuthError
from app.services.session import create_session

router = APIRouter(prefix="/admin", tags=["admin-auth"])

@router.get("/login")
async def admin_login_form(
    request: Request,
    templates = Depends(get_templates),
    user = Depends(get_current_user_optional)
):
    """관리자 로그인 폼"""
    if user and user.role == UserRole.ADMIN:
        return RedirectResponse(url="/admin", status_code=303)

    return templates.TemplateResponse(
        request,
        "admin/login.html",
        {"errors": {}}
    )

@router.post("/login")
async def admin_login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    session: Session = Depends(get_session),
    templates = Depends(get_templates)
):
    """관리자 로그인 처리"""
    # 가입할 때와 같은 규칙으로 이메일을 맞춤
    email = email.strip().lower()

    try:
        user_login = UserLogin(email=email, password=password)
        user = authenticate_user(session, user_login)

        # 관리자가 아니어도 일반 로그인 실패와 같은 메시지를 보여 줌
        if user.role != UserRole.ADMIN:
            raise AuthError("이메일 또는 비밀번호가 올바르지 않습니다")

        response = RedirectResponse(url="/admin", status_code=303)
        create_session(response, user.id)
        return response

    except AuthError as e:
        return templates.TemplateResponse(
            request,
            "admin/login.html",
            {
                "errors": {"general": str(e)},
                "email": email
            }
        )
