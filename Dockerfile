# 빌드 스테이지
FROM python:3.12-slim AS builder

WORKDIR /app

# 의존성 설치
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# 실행 스테이지
FROM python:3.12-slim

WORKDIR /app

# 시스템 의존성 (Pillow용)
RUN apt-get update && apt-get install -y \
    libjpeg62-turbo \
    libpng16-16 \
    && rm -rf /var/lib/apt/lists/*

# Python 패키지 복사
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# 앱 복사
COPY . .

# 환경 변수
ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
ENV TZ=Asia/Seoul

# root가 아닌 사용자로 실행
RUN useradd -m app && mkdir -p /app/uploads && chown -R app:app /app
USER app

# 포트
EXPOSE 8000

# 실행 (Nginx 같은 프록시 뒤에서 쓰는 헤더 옵션)
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
