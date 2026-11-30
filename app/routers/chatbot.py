from fastapi import APIRouter, Depends, Request

from app.dependencies import get_current_user, get_templates

router = APIRouter(tags=["chatbot"])


@router.get("/chatbot", dependencies=[Depends(get_current_user)])
async def chatbot_page(request: Request, templates=Depends(get_templates)):
    """챗봇 화면 (로그인한 사용자만)"""
    return templates.TemplateResponse(request, "chatbot.html", {})
