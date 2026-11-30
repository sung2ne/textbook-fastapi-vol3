import asyncio
import logging
from dataclasses import dataclass, field
from enum import Enum

from app.models.content_generation import ContentType
from app.services.ai.guard import AIQuotaExceeded, fill_template, wrap_untrusted
from app.services.ai.utils import AIResponseError
from app.services.content_generation.common import (
    ProductNotFound, ask_json, load_product, need_text, product_block, save_content, text_list
)

logger = logging.getLogger(__name__)


class MarketingChannel(str, Enum):
    """마케팅 채널"""
    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"
    EMAIL = "email"
    BANNER = "banner"
    PUSH = "push"      # 앱 푸시
    SMS = "sms"


@dataclass
class MarketingCopy:
    """마케팅 문구"""
    channel: MarketingChannel
    headline: str          # 제목/헤드라인
    body: str              # 본문
    cta: str               # Call to Action
    hashtags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "channel": self.channel.value,
            "headline": self.headline,
            "body": self.body,
            "cta": self.cta,
            "hashtags": self.hashtags
        }


# 글자 수는 이 책이 정한 기준입니다. 실제 한도는 각 채널과 발송 업체의 규격을 확인하세요.
CHANNEL_SPECS = {
    MarketingChannel.INSTAGRAM: {
        "headline_max": 50, "body_max": 2200, "tone": "트렌디하고 감성적인",
        "include_hashtags": True, "include_emoji": True
    },
    MarketingChannel.FACEBOOK: {
        "headline_max": 80, "body_max": 500, "tone": "친근하고 정보 전달적인",
        "include_hashtags": False, "include_emoji": True
    },
    MarketingChannel.EMAIL: {
        "headline_max": 60, "body_max": 300, "tone": "전문적이고 설득력 있는",  # 제목줄, 프리뷰
        "include_hashtags": False, "include_emoji": False
    },
    MarketingChannel.BANNER: {
        "headline_max": 30, "body_max": 50, "tone": "임팩트 있고 간결한",
        "include_hashtags": False, "include_emoji": False
    },
    MarketingChannel.PUSH: {
        "headline_max": 40, "body_max": 100, "tone": "긴급하고 흥미로운",
        "include_hashtags": False, "include_emoji": True
    },
    MarketingChannel.SMS: {
        "headline_max": 0, "body_max": 45, "tone": "간결하고 행동 유도하는",  # 제목 없음, 짧게
        "include_hashtags": False, "include_emoji": False
    }
}


MARKETING_PROMPT = """다음 상품의 {channel} 마케팅 문구를 작성하세요.

{product_info}

타겟: {target_audience}

== 채널 스펙 ==
- 톤: {tone}
- 헤드라인: {headline_max}자 이내 (0이면 헤드라인은 빈 문자열)
- 본문: {body_max}자 이내
- 해시태그: {include_hashtags}
- 이모지: {include_emoji}

== 작성 규칙 ==
- 상품 정보에 없는 사실(성능 수치, 할인율, 인증)은 쓰지 않습니다.
- 과장된 표현은 피합니다.
{extra_guide}
== 프로모션 정보 ==
{promotion}

다음 키를 가진 JSON 객체 하나로 응답하세요.
- headline: 제목/헤드라인(문자열)
- body: 본문(문자열)
- cta: 행동 유도 문구(문자열)
- hashtags: 해시태그(문자열 배열, 없으면 빈 배열)
"""


class MarketingCopyGenerator:
    """마케팅 문구 생성기"""

    async def generate(
        self,
        product_id: int,
        channel: MarketingChannel,
        user_id: int,
        promotion: str | None = None,
        target_audience: str = "2030 직장인",
        extra_guide: str = "",
        label: str = ""
    ) -> tuple[int, MarketingCopy]:
        """마케팅 문구 생성. extra_guide는 A/B 스타일·시즌 같은 추가 지시, label은 저장할 때 구분하는 이름"""
        spec = CHANNEL_SPECS[channel]
        info = load_product(product_id)

        prompt = fill_template(
            MARKETING_PROMPT,
            channel=channel.value,
            product_info=product_block(info),
            target_audience=target_audience[:50],
            tone=spec["tone"],
            headline_max=str(spec["headline_max"]),
            body_max=str(spec["body_max"]),
            include_hashtags="포함" if spec["include_hashtags"] else "미포함",
            include_emoji="사용" if spec["include_emoji"] else "미사용",
            extra_guide=extra_guide,
            promotion=wrap_untrusted("프로모션", promotion[:200]) if promotion else "없음"
        )

        data, response = await ask_json(prompt, user_id, max_tokens=1200)
        result = self._validate(data, channel, spec)  # 검사를 통과한 것만 저장한다

        content_id = save_content(
            product_id, ContentType.MARKETING, "ko", result.to_dict(), response,
            extra={"channel": channel.value, "label": label}
        )

        return content_id, result

    def _validate(self, data: dict, channel: MarketingChannel, spec: dict) -> MarketingCopy:
        """응답 검사. 글자 수 제한을 넘으면 잘라 쓰지 않고 실패로 봅니다(문장이 중간에서 끊기므로)."""
        headline = "" if spec["headline_max"] == 0 else need_text(data, "headline", 1000)
        body = need_text(data, "body", 5000)
        cta = need_text(data, "cta", 100)

        if len(headline) > spec["headline_max"] or len(body) > spec["body_max"]:
            raise AIResponseError("채널 글자 수 제한을 넘었습니다")

        hashtags = text_list(data.get("hashtags"), 10, 30) if spec["include_hashtags"] else []

        return MarketingCopy(channel, headline, body, cta, hashtags)


class MultiChannelGenerator:
    """멀티 채널 문구 생성"""

    async def generate_all_channels(
        self,
        product_id: int,
        user_id: int,
        channels: list[MarketingChannel] | None = None,
        promotion: str | None = None
    ) -> tuple[dict[MarketingChannel, MarketingCopy], list[str]]:
        """모든 채널 문구 생성. (성공한 채널별 문구, 실패한 채널 이름)을 돌려줍니다."""
        channels = channels or list(MarketingChannel)
        generator = MarketingCopyGenerator()
        results: dict[MarketingChannel, MarketingCopy] = {}
        failed: list[str] = []

        async def generate_one(channel: MarketingChannel):
            try:
                _, copy = await generator.generate(product_id, channel, user_id, promotion)
                results[channel] = copy
            except (ProductNotFound, AIQuotaExceeded):
                raise  # 채널 하나의 실패가 아니라 요청 전체의 문제입니다(404·429로 답합니다)
            except Exception as e:
                logger.warning("%s 문구 생성 실패: %s", channel.value, type(e).__name__)
                failed.append(channel.value)

        await asyncio.gather(*[generate_one(ch) for ch in channels])

        return results, failed


class ABTestCopyGenerator:
    """A/B 테스트 문구 생성"""

    VARIATION_STYLES = {
        "emotional": "감성적이고 공감을 이끄는 스토리텔링 방식",
        "rational": "논리적이고 기능/혜택 중심의 설득 방식",
        "urgent": "긴급함과 희소성을 강조하는 방식(근거 없는 마감 시한은 만들지 않습니다)",
        "social": "사회적 증거를 강조하는 방식(상품 정보에 없는 후기나 수치는 만들지 않습니다)"
    }

    async def generate_variations(
        self,
        product_id: int,
        channel: MarketingChannel,
        user_id: int,
        num_variations: int = 3
    ) -> list[tuple[int, str, MarketingCopy]]:
        """A/B 테스트용 변형 생성. (콘텐츠 번호, 스타일 이름, 문구) 목록"""
        generator = MarketingCopyGenerator()
        variations = []

        for style in list(self.VARIATION_STYLES)[:num_variations]:
            content_id, copy = await generator.generate(
                product_id, channel, user_id,
                extra_guide=f"- 스타일: {self.VARIATION_STYLES[style]}\n",
                label=style
            )
            variations.append((content_id, style, copy))

        return variations


class SeasonalCopyGenerator:
    """시즌/이벤트 문구 생성"""

    SEASONAL_THEMES = {
        "spring": "봄맞이, 새출발, 산뜻한, 벚꽃",
        "summer": "여름, 시원한, 바캉스, 휴가",
        "fall": "가을, 단풍, 감성적인, 따뜻한",
        "winter": "겨울, 연말, 따뜻한, 선물",
        "new_year": "새해, 신년, 새로운 시작",
        "chuseok": "추석, 명절, 선물, 감사",
        "christmas": "크리스마스, 선물, 연말, 따뜻한"
    }

    async def generate(
        self,
        product_id: int,
        channel: MarketingChannel,
        user_id: int,
        season_or_event: str,
        discount_rate: int | None = None
    ) -> tuple[int, MarketingCopy]:
        """시즌 문구 생성"""
        theme = self.SEASONAL_THEMES.get(season_or_event, season_or_event[:50])
        promotion = f"할인율: {discount_rate}%" if discount_rate else None

        return await MarketingCopyGenerator().generate(
            product_id, channel, user_id,
            promotion=promotion,
            extra_guide="- 시즌 분위기를 살립니다.\n" + wrap_untrusted("시즌 테마", theme) + "\n",
            label=f"season:{season_or_event[:30]}"
        )
