import json
from datetime import datetime

from sqlmodel import Session, col, select

from app.database import engine
from app.models import Product
from app.models.content_generation import ContentStatus, ContentType, GeneratedContent
from dataclasses import dataclass
from app.services.ai.guard import fill_template, wrap_untrusted
from app.services.ai.utils import AIResponseError
from app.services.content_generation.common import ask_json, text_list


class ContentNotFound(ValueError):
    """없는 콘텐츠"""


class InvalidState(ValueError):
    """지금 상태에서는 할 수 없는 동작"""


class InvalidContent(ValueError):
    """형식이 틀린 입력"""


def _get(session: Session, content_id: int) -> GeneratedContent:
    content = session.get(GeneratedContent, content_id)
    if not content:
        raise ContentNotFound(f"콘텐츠를 찾을 수 없습니다: {content_id}")

    return content


def _require(content: GeneratedContent, *allowed: ContentStatus):
    if content.status not in allowed:
        names = "·".join(s.value for s in allowed)
        raise InvalidState(f"{names} 상태에서만 할 수 있습니다(지금은 {content.status.value}).")


class ContentWorkflow:
    """콘텐츠 워크플로우"""

    def submit_for_review(self, content_id: int) -> int:
        """검수 요청: draft -> pending"""
        with Session(engine) as session:
            content = _get(session, content_id)
            _require(content, ContentStatus.DRAFT)

            content.status = ContentStatus.PENDING
            content.extra = {**content.extra, "submitted_at": datetime.now().isoformat()}
            session.commit()

            return content.id

    def approve(self, content_id: int, reviewer_id: int, edited_content: str | None = None) -> int:
        """승인: pending -> approved. 관리자가 고친 내용이 있으면 그것으로 바꿔 저장합니다."""
        with Session(engine) as session:
            content = _get(session, content_id)
            _require(content, ContentStatus.PENDING)

            extra = dict(content.extra)
            if edited_content:
                self._check_edited(content, edited_content)
                content.content = edited_content
                extra["edited_by_admin"] = True

            content.status = ContentStatus.APPROVED
            content.approved_by = reviewer_id
            content.approved_at = datetime.now()
            content.extra = extra
            session.commit()

            return content.id

    def _check_edited(self, content: GeneratedContent, edited: str):
        """수정한 내용은 원래와 같은 항목을 가진 JSON 객체여야 합니다. 아니면 게시 때 읽지 못합니다."""
        try:
            new = json.loads(edited)
            old = json.loads(content.content)
        except json.JSONDecodeError:
            raise InvalidContent("수정한 내용이 올바른 JSON이 아닙니다.")

        if not isinstance(new, dict) or set(new) != set(old):
            raise InvalidContent("수정한 내용의 항목이 원래 콘텐츠와 다릅니다.")

    def reject(self, content_id: int, reviewer_id: int, feedback: str) -> int:
        """반려: pending -> rejected"""
        with Session(engine) as session:
            content = _get(session, content_id)
            _require(content, ContentStatus.PENDING)

            content.status = ContentStatus.REJECTED
            content.extra = {
                **content.extra,
                "rejected_by": reviewer_id,
                "rejected_at": datetime.now().isoformat(),
                "feedback": feedback
            }
            session.commit()

            return content.id

    def publish(self, content_id: int) -> int:
        """게시: approved -> published.

        상품 설명은 상품에 적용하되 기존 설명을 먼저 archived 행으로 보관합니다.
        같은 상품·종류·언어로 이미 게시한 것은 archived로 내려 한 번에 하나만 게시 상태로 둡니다.
        마케팅 문구는 채널마다 따로 쓰므로 서로 내리지 않습니다.
        """
        with Session(engine) as session:
            content = _get(session, content_id)
            _require(content, ContentStatus.APPROVED)

            if content.content_type != ContentType.MARKETING:
                earlier = session.exec(
                    select(GeneratedContent).where(
                        GeneratedContent.product_id == content.product_id,
                        GeneratedContent.content_type == content.content_type,
                        GeneratedContent.language == content.language,
                        GeneratedContent.status == ContentStatus.PUBLISHED
                    )
                ).all()
                for row in earlier:
                    row.status = ContentStatus.ARCHIVED

            if content.content_type == ContentType.DESCRIPTION:
                self._apply_description(session, content)

            content.status = ContentStatus.PUBLISHED
            content.extra = {**content.extra, "published_at": datetime.now().isoformat()}
            session.commit()

            return content.id

    def _apply_description(self, session: Session, content: GeneratedContent):
        product = session.get(Product, content.product_id)
        data = json.loads(content.content)
        if not product or not isinstance(data.get("description"), str):
            raise InvalidContent("설명을 상품에 적용할 수 없습니다.")

        if product.description:  # 판매자가 쓴 원문을 잃지 않도록 보관
            session.add(GeneratedContent(
                product_id=product.id,
                content_type=ContentType.DESCRIPTION,
                language="ko",
                content=json.dumps({"description": product.description}, ensure_ascii=False),
                extra={"source": "original", "replaced_by": content.id},
                provider="manual",
                model="-",
                status=ContentStatus.ARCHIVED
            ))

        product.description = data["description"]
        product.updated_at = datetime.now()

    def list_contents(
        self,
        status: ContentStatus | None = None,
        content_type: ContentType | None = None,
        limit: int = 50,
        offset: int = 0
    ) -> list[GeneratedContent]:
        """목록 조회. status를 주지 않으면 모든 상태."""
        with Session(engine) as session:
            query = select(GeneratedContent)
            if status:
                query = query.where(GeneratedContent.status == status)
            if content_type:
                query = query.where(GeneratedContent.content_type == content_type)

            return session.exec(
                query.order_by(col(GeneratedContent.created_at).desc()).offset(offset).limit(limit)
            ).all()


@dataclass
class AutoReviewResult:
    """자동 검수 결과"""
    passed: bool
    score: float
    issues: list[str]       # 고쳐야 할 점
    flags: list[str]        # 확인이 필요한 표현(판정에는 쓰지 않음)
    suggestions: list[str]


REVIEW_PROMPT = """다음 상품 콘텐츠의 품질을 점검하세요.

{content}

점검 항목: 문법 오류, 어색한 표현, 과장·허위로 보이는 표현, 맞춤법.

다음 키를 가진 JSON 객체 하나로 응답하세요.
- score: 0.0에서 1.0 사이의 숫자(1.0이 가장 좋음)
- issues: 문제점(문자열 배열, 없으면 빈 배열)
- suggestions: 개선 제안(문자열 배열, 없으면 빈 배열)
"""


class AutoContentReviewer:
    """자동 콘텐츠 검수"""

    # 근거 없이 쓰면 문제가 될 수 있는 표현(단어 자체가 금지는 아님)
    CHECK_EXPRESSIONS = [
        "최고", "최상", "세계 최초", "업계 1위",   # 비교·최상급 표현
        "100% 효과", "무조건", "절대",             # 단정 표현
        "의약품", "치료", "암 예방"                # 효능을 암시하는 표현
    ]

    # 유형별로 길이를 잴 필드와 허용 범위
    LIMITS = {
        ContentType.DESCRIPTION: ("description", 100, 1000),
        ContentType.MARKETING: ("body", 10, 2200),
        ContentType.SEO: ("meta_description", 50, 300),
        ContentType.TRANSLATION: ("description", 0, 5000),
    }

    async def review(self, content_id: int, user_id: int) -> AutoReviewResult:
        """자동 검수. AI 점검을 하지 못하면 예외를 올립니다."""
        with Session(engine) as session:
            content = _get(session, content_id)
            data = json.loads(content.content)
            content_type = content.content_type

        issues = []
        length_issue = self._check_length(data, content_type)
        if length_issue:
            issues.append(length_issue)

        text = self._all_text(data)
        flags = [w for w in self.CHECK_EXPRESSIONS if w in text]

        prompt = fill_template(REVIEW_PROMPT, content=wrap_untrusted("검수할 콘텐츠", text[:4000]))
        ai, _ = await ask_json(prompt, user_id, max_tokens=800, small=True)

        score = ai.get("score")
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise AIResponseError("응답에 score 값이 없습니다")
        score = max(0.0, min(1.0, float(score)))

        issues.extend(text_list(ai.get("issues"), 10, 200))

        return AutoReviewResult(
            passed=score >= 0.7 and length_issue is None,
            score=score,
            issues=issues,
            flags=flags,
            suggestions=text_list(ai.get("suggestions"), 10, 200)
        )

    def _all_text(self, data: dict) -> str:
        """JSON 안의 문자열(목록 안의 문자열 포함)을 이어 붙입니다."""
        parts = []
        for value in data.values():
            if isinstance(value, str):
                parts.append(value)
            elif isinstance(value, list):
                parts.extend(v for v in value if isinstance(v, str))

        return "\n".join(parts)

    def _check_length(self, data: dict, content_type: ContentType) -> str | None:
        """유형에 맞는 필드의 길이를 점검합니다."""
        key, min_len, max_len = self.LIMITS[content_type]
        value = data.get(key, "")
        length = len(value) if isinstance(value, str) else 0

        if length < min_len:
            return f"{key}가 너무 짧습니다 ({length}자 < {min_len}자)"
        if length > max_len:
            return f"{key}가 너무 깁니다 ({length}자 > {max_len}자)"

        return None
