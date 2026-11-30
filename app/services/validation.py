from pydantic import ValidationError

def form_errors(exc: ValidationError, messages: dict[str, str] | None = None) -> dict[str, str]:
    """ValidationError를 {필드 이름: 화면에 보일 메시지}로 바꿉니다."""
    messages = messages or {}
    errors: dict[str, str] = {}
    for error in exc.errors():
        field = str(error["loc"][0]) if error["loc"] else "general"
        if field not in errors:
            errors[field] = messages.get(field) or error["msg"].removeprefix("Value error, ")
    return errors
