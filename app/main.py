from contextlib import asynccontextmanager
import asyncio
from pathlib import Path

from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from starlette.middleware.gzip import GZipMiddleware
from app.middleware.timing import TimingMiddleware
from app.database import get_session
from app.dependencies import get_templates
from app.crud import product as product_crud, category as category_crud
from app.routers import products
from app.routers.admin import categories as admin_categories
from app.routers.admin import products as admin_products
from app.routers import auth
from app.routers import mypage
from app.routers import cart
from app.routers.cart import page_router as cart_page_router
from app.routers import checkout
from app.routers import orders
from app.routers import payment
from app.routers.admin import orders as admin_orders
from app.routers import webhook
from app.routers.admin import auth as admin_auth
from app.routers.admin import dashboard as admin_dashboard
from app.routers.admin import users as admin_users
from app.routers import chat
from app.routers import ws  # WebSocket 라우터
from app.routers import notification
from app.routers import notification_pages
from app.routers import chatbot
from app.routers import recommendations
from app.routers import reviews
from app.routers import review_admin
from app.routers import content_admin
from app.routers import search
from app.routers import recommendation_stream
from app.routers import product_ai
from app.routers import notification_stream
from app.routers.health import router as health_router
from app.services.recommendation.rebuild import rebuild_loop
from app.routers import test
from app.redis import get_redis, close_redis
from app.services.fcm import init_firebase
from app.services.pubsub_manager import pubsub_manager
from app.logging_config import setup_logging
from fastapi.responses import FileResponse

# 경로 설정
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

setup_logging()

@asynccontextmanager
async def lifespan(app: FastAPI):
    """앱 시작/종료 시 실행"""
    print(f"🚀 {settings.SITE_NAME} 시작")
    client = await get_redis()
    await client.ping()  # 연결은 첫 명령에서 열리므로 ping으로 실제 연결을 확인합니다
    print("✓ Redis 연결됨")
    rebuild_task = asyncio.create_task(rebuild_loop())
    if init_firebase():
        print("✓ Firebase 초기화됨")
    else:
        print("Firebase 서비스 계정 키가 없어 푸시 알림은 보내지 않습니다")
    yield
    rebuild_task.cancel()
    await pubsub_manager.close_all()
    await close_redis()
    print("✓ Redis 연결 종료")
    print(f"👋 {settings.SITE_NAME} 종료")

app = FastAPI(
    title=settings.SITE_NAME,
    description="FastAPI로 만든 쇼핑몰",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 플래시 메시지용 세션
app.add_middleware(SessionMiddleware, secret_key=settings.SECRET_KEY)

# 응답 압축(1KB 이상)과 요청 시간 측정
app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(TimingMiddleware, slow_seconds=1.0)

# 정적 파일
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# 업로드 폴더가 없으면 StaticFiles가 시작할 때 오류를 내므로 먼저 만들어 둡니다
Path(settings.UPLOAD_DIR).mkdir(exist_ok=True)

# 업로드 폴더 서빙
app.mount("/uploads", StaticFiles(directory=settings.UPLOAD_DIR), name="uploads")

app.include_router(products.router)
app.include_router(admin_categories.router)
app.include_router(admin_products.router)

@app.get("/")
async def home(
    request: Request,
    session: Session = Depends(get_session),
    templates = Depends(get_templates)
):
    """홈 페이지"""
    featured_products = product_crud.get_products(
        session,
        featured_only=True,
        limit=4
    )
    categories = category_crud.get_categories(session)

    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "featured_products": featured_products,
            "categories": categories
        }
    )

@app.get("/health")
async def health():
    """헬스 체크"""
    return {"status": "ok"}

app.include_router(auth.router)

app.include_router(mypage.router)

app.include_router(cart.router)

app.include_router(cart_page_router)

app.include_router(checkout.router)

app.include_router(orders.router)

app.include_router(payment.router)

app.include_router(admin_orders.router)
app.include_router(webhook.router)

app.include_router(admin_auth.router)

app.include_router(admin_dashboard.router)

app.include_router(admin_users.router)

app.include_router(chat.router)

# WebSocket 라우터
app.include_router(ws.router)
app.include_router(notification.router)
app.include_router(notification_pages.router)
app.include_router(chatbot.router)
app.include_router(recommendations.router)
app.include_router(recommendations.api_router)
app.include_router(reviews.router)
app.include_router(review_admin.router)
app.include_router(review_admin.page_router)
app.include_router(content_admin.router)
app.include_router(content_admin.page_router)
app.include_router(search.router)
app.include_router(recommendation_stream.router)
app.include_router(product_ai.router)
app.include_router(notification_stream.router)
app.include_router(health_router)

# 연동 확인용 (개발 모드에서만)
if settings.DEBUG:
    app.include_router(test.router)


@app.get("/firebase-messaging-sw.js", include_in_schema=False)
async def firebase_messaging_sw():
    """FCM 서비스 워커는 사이트 루트에서 제공되어야 한다"""
    return FileResponse(
        STATIC_DIR / "firebase-messaging-sw.js",
        media_type="application/javascript"
    )
