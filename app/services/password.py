from passlib.context import CryptContext
import re

# bcrypt는 비밀번호의 앞 72바이트만 사용합니다
MAX_PASSWORD_BYTES = 72

# bcrypt 설정
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

def hash_password(password: str) -> str:
    """비밀번호 해싱"""
    return pwd_context.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """비밀번호 검증"""
    # 72바이트를 넘는 입력은 뒤가 잘려 앞부분만 같아도 통과하므로 처음부터 거절
    if len(plain_password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return False
    return pwd_context.verify(plain_password, hashed_password)

class PasswordError(Exception):
    """비밀번호 오류"""
    pass

def validate_password(password: str) -> None:
    """
    비밀번호 정책 검증
    - 최소 8자
    - 최대 72바이트 (bcrypt가 쓰는 길이)
    - 영문, 숫자 포함
    """
    if len(password) < 8:
        raise PasswordError("비밀번호는 8자 이상이어야 합니다")

    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        raise PasswordError("비밀번호는 72바이트(영문 72자, 한글 24자) 이하여야 합니다")

    if not re.search(r"[A-Za-z]", password):
        raise PasswordError("비밀번호에 영문자를 포함해야 합니다")

    if not re.search(r"\d", password):
        raise PasswordError("비밀번호에 숫자를 포함해야 합니다")
