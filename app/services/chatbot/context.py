import json
from dataclasses import dataclass, field
from datetime import datetime

from app.redis import get_redis
import re
from sqlmodel import Session
from app.crud import order as order_crud
from app.crud import user as user_crud
from app.database import engine
from app.services.ai import ai_service
from app.services.ai.guard import UNTRUSTED_RULE, wrap_untrusted

MAX_MESSAGES = 50  # 컨텍스트에 남기는 최대 메시지 수


@dataclass
class ConversationMessage:
    """대화 메시지"""
    role: str  # user, assistant
    content: str
    timestamp: datetime = field(default_factory=datetime.now)
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "role": self.role,
            "content": self.content,
            "timestamp": self.timestamp.isoformat(),
            "metadata": self.metadata
        }

    @classmethod
    def from_dict(cls, data: dict) -> "ConversationMessage":
        return cls(
            role=data["role"],
            content=data["content"],
            timestamp=datetime.fromisoformat(data["timestamp"]),
            metadata=data.get("metadata", {})
        )


@dataclass
class ConversationContext:
    """대화 컨텍스트"""
    user_id: int
    session_id: str
    messages: list[ConversationMessage] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)  # 사용자 정보, 마지막 주문번호 등
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)

    def get_messages_for_ai(self, limit: int = 10) -> list[dict]:
        """AI API용 메시지 목록"""
        recent = self.messages[-limit:]

        # 대화가 사용자 메시지로 시작해야 하는 공급자가 있어서, 잘라 낸 앞쪽의 assistant 메시지는 뺀다
        while recent and recent[0].role != "user":
            recent = recent[1:]

        return [{"role": m.role, "content": m.content} for m in recent]

    def get_last_user_message(self) -> str | None:
        """마지막 사용자 메시지"""
        for msg in reversed(self.messages):
            if msg.role == "user":
                return msg.content
        return None


class ContextManager:
    """대화 컨텍스트 관리자"""

    def __init__(self, ttl: int = 3600):  # 1시간 유지
        self.ttl = ttl

    def _make_key(self, user_id: int, session_id: str) -> str:
        """Redis 키 생성"""
        return f"chatbot:context:{user_id}:{session_id}"

    async def get_context(
        self,
        user_id: int,
        session_id: str | None = None
    ) -> ConversationContext:
        """컨텍스트 조회 (없으면 생성)"""
        if not session_id:
            session_id = f"default_{user_id}"

        key = self._make_key(user_id, session_id)
        redis = await get_redis()

        data = await redis.get(key)

        if data:
            context_data = json.loads(data)
            return ConversationContext(
                user_id=user_id,
                session_id=session_id,
                messages=[
                    ConversationMessage.from_dict(m)
                    for m in context_data.get("messages", [])
                ],
                metadata=context_data.get("metadata", {}),
                created_at=datetime.fromisoformat(context_data["created_at"]),
                updated_at=datetime.now()
            )

        # 새 컨텍스트 생성
        return ConversationContext(
            user_id=user_id,
            session_id=session_id
        )

    async def save_context(self, context: ConversationContext):
        """컨텍스트 저장"""
        key = self._make_key(context.user_id, context.session_id)
        redis = await get_redis()

        data = {
            "messages": [m.to_dict() for m in context.messages],
            "metadata": context.metadata,
            "created_at": context.created_at.isoformat(),
            "updated_at": datetime.now().isoformat()
        }

        await redis.setex(key, self.ttl, json.dumps(data, ensure_ascii=False))

    async def add_message(
        self,
        user_id: int,
        session_id: str | None,
        role: str,
        content: str,
        metadata: dict | None = None
    ):
        """메시지 추가"""
        context = await self.get_context(user_id, session_id)

        context.messages.append(ConversationMessage(
            role=role,
            content=content,
            metadata=metadata or {}
        ))

        # 메시지 수 제한 (최근 MAX_MESSAGES개만 유지)
        if len(context.messages) > MAX_MESSAGES:
            context.messages = context.messages[-MAX_MESSAGES:]

        await self.save_context(context)

    async def update_metadata(
        self,
        user_id: int,
        session_id: str | None,
        **kwargs
    ):
        """메타데이터 업데이트"""
        context = await self.get_context(user_id, session_id)
        context.metadata.update(kwargs)
        await self.save_context(context)

    async def clear_context(self, user_id: int, session_id: str | None = None):
        """컨텍스트 삭제"""
        if not session_id:
            session_id = f"default_{user_id}"

        key = self._make_key(user_id, session_id)
        redis = await get_redis()
        await redis.delete(key)


def _clean_name(name: str) -> str:
    """프롬프트에 넣을 이름에서 줄바꿈 같은 제어 문자를 지우고 30자로 자른다"""
    return re.sub(r"[\x00-\x1f\x7f]", " ", name).strip()[:30]


def enrich_context_with_user_info(context: ConversationContext) -> None:
    """고객 이름과 최근 주문을 컨텍스트 메타데이터에 채운다 (이 값은 저장하지 않는다)"""
    # DB는 읽는 동안만 연다
    with Session(engine) as session:
        user = user_crud.get_user(session, context.user_id)
        if user is None:
            return

        context.metadata["user_name"] = _clean_name(user.name)

        orders = order_crud.get_user_orders(session, user.id, limit=3)
        context.metadata["recent_orders"] = [
            {
                "order_number": o.order_number,
                "status": o.status.value,
                "amount": o.final_price
            }
            for o in orders
        ]


async def summarize_context(context: ConversationContext) -> str | None:
    """긴 대화 요약"""
    if len(context.messages) < 20:
        return None

    # 오래된 메시지들
    old_messages = context.messages[:-10]
    history = "\n".join(f"{m.role}: {m.content}" for m in old_messages)

    # 요약은 저가 모델(small=True)로 충분하다. 대화 내용은 외부 글이므로 구분 기호로 감싼다
    response = await ai_service.chat(
        messages=[{"role": "user", "content": wrap_untrusted("지난 대화", history)}],
        system="다음 대화를 3문장 이내로 요약하세요. " + UNTRUSTED_RULE,
        small=True,
        max_tokens=400
    )

    return response.content
