from typing import Literal
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache

class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # 데이터베이스
    DATABASE_URL: str

    # 서명용 비밀 키 (비어 있거나 32자보다 짧으면 기동하지 않음)
    SECRET_KEY: str = Field(min_length=32)

    # 앱 설정
    DEBUG: bool = False
    SITE_NAME: str = "FastAPI Shop"

    # 파일 업로드
    UPLOAD_DIR: str = "uploads"
    MAX_UPLOAD_SIZE: int = 5 * 1024 * 1024  # 5MB

    # CORS
    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://localhost:8000",
    ]

    # 결제
    TOSS_CLIENT_KEY: str = ""
    TOSS_SECRET_KEY: str = ""
    TOSS_WEBHOOK_SECURITY_KEY: str = ""

    # URL
    BASE_URL: str = "http://localhost:8000"

    # Redis
    REDIS_URL: str = "redis://localhost:6379"

    # Firebase (푸시 알림): 서비스 계정 키 파일 경로
    FIREBASE_CREDENTIALS_PATH: str = "firebase-credentials.json"

    # AI API 키
    OPENAI_API_KEY: str = ""
    ANTHROPIC_API_KEY: str = ""
    GOOGLE_API_KEY: str = ""

    # AI 기본 공급자
    AI_DEFAULT_PROVIDER: Literal["openai", "claude", "gemini"] = "openai"

    # AI 모델 이름 (기준일 2026-11-30). 코드는 이 값만 참조합니다.
    # SMALL은 분류·요약처럼 가볍고 반복되는 작업에 씁니다.
    AI_MODEL_OPENAI: str = "gpt-6.2-sol"
    AI_MODEL_OPENAI_SMALL: str = "gpt-6-luna"
    AI_MODEL_CLAUDE: str = "claude-sonnet-5-5"
    AI_MODEL_CLAUDE_SMALL: str = "claude-haiku-5-5"
    AI_MODEL_GEMINI: str = "gemini-3.8-flash"
    AI_MODEL_GEMINI_SMALL: str = "gemini-3.5-flash-lite"

@lru_cache
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
