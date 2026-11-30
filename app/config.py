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

@lru_cache
def get_settings() -> Settings:
    return Settings()

settings = get_settings()
