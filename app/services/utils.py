import re

def normalize_phone(phone: str) -> str | None:
    """연락처 정규화"""
    if not phone:
        return None

    # 숫자만 추출
    digits = re.sub(r"\D", "", phone)

    # 10-11자리 확인
    if len(digits) == 10:
        return f"{digits[:3]}-{digits[3:6]}-{digits[6:]}"
    elif len(digits) == 11:
        return f"{digits[:3]}-{digits[3:7]}-{digits[7:]}"

    return phone  # 형식이 맞지 않으면 원본 반환

def safe_next(next_url: str | None) -> str:
    """로그인 뒤 이동할 주소가 이 사이트 안의 경로인지 확인 (아니면 홈)"""
    if not next_url or not next_url.startswith("/"):
        return "/"
    if next_url.startswith("//") or "\\" in next_url:
        return "/"
    return next_url
