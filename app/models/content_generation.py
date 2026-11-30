from datetime import datetime
from enum import Enum

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import SQLModel, Field


class ContentType(str, Enum):
    """콘텐츠 유형"""
    DESCRIPTION = "description"  # 상품 설명
    MARKETING = "marketing"      # 마케팅 문구
    SEO = "seo"                  # SEO 메타데이터
    TRANSLATION = "translation"  # 번역


class ContentStatus(str, Enum):
    """콘텐츠 상태"""
    DRAFT = "draft"          # 생성됨 (미검수)
    PENDING = "pending"      # 검수 대기
    APPROVED = "approved"    # 승인됨
    REJECTED = "rejected"    # 반려됨
    PUBLISHED = "published"  # 게시됨
    ARCHIVED = "archived"    # 게시 때 밀려난 이전 원문


class GeneratedContent(SQLModel, table=True):
    """생성된 콘텐츠"""
    __tablename__ = "generated_contents"

    id: int | None = Field(default=None, primary_key=True)
    product_id: int = Field(foreign_key="products.id", index=True)
    content_type: ContentType = Field(index=True)
    language: str = Field(default="ko", max_length=10)  # ko, en, ja, zh-CN, zh-TW, vi, th

    # 생성 결과 (JSON 문자열)
    content: str
    # 채널·톤 같은 부가 정보. 이름을 metadata로 쓰면 SQLAlchemy 예약어와 겹칩니다.
    extra: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))

    # AI 정보 (ai_service가 돌려준 값을 그대로 저장)
    provider: str = Field(max_length=20)
    model: str = Field(max_length=100)
    prompt_tokens: int = 0
    completion_tokens: int = 0

    # 검수 상태
    status: ContentStatus = Field(default=ContentStatus.DRAFT, index=True)
    approved_by: int | None = Field(default=None, foreign_key="users.id")
    approved_at: datetime | None = None

    created_at: datetime = Field(default_factory=datetime.now, index=True)


class ContentTemplate(SQLModel, table=True):
    """콘텐츠 템플릿"""
    __tablename__ = "content_templates"

    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(max_length=100)  # 템플릿 이름
    content_type: ContentType
    category_id: int | None = Field(default=None, foreign_key="categories.id")  # 특정 카테고리용

    # 프롬프트
    system_prompt: str  # 기본 시스템 프롬프트 뒤에 덧붙일 글
    user_prompt_template: str  # {product_info}, {category_guide}, {tone_guide} 자리 포함

    # 설정
    tone: str = Field(default="friendly", max_length=20)  # formal, casual, friendly, luxury
    max_length: int = 500

    is_active: bool = True
    created_at: datetime = Field(default_factory=datetime.now)


class TermTranslation(SQLModel, table=True):
    """번역 용어집 (Ch 04)"""
    __tablename__ = "term_translations"
    __table_args__ = (
        UniqueConstraint("source_text", "target_lang", "category", name="uq_term_translation"),
    )

    id: int | None = Field(default=None, primary_key=True)
    source_text: str = Field(max_length=200, index=True)
    source_lang: str = Field(default="ko", max_length=10)
    target_text: str = Field(max_length=500)
    target_lang: str = Field(max_length=10)
    category: str = Field(default="general", max_length=50)
    created_at: datetime = Field(default_factory=datetime.now)
