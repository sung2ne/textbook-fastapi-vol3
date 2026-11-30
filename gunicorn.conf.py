import os

# 서버 소켓
bind = "0.0.0.0:8000"

# 워커 프로세스: 코어 수가 아니라 컨테이너에 줄 메모리를 기준으로 정한다
workers = int(os.getenv("WEB_CONCURRENCY", "4"))
worker_class = "uvicorn_worker.UvicornWorker"
timeout = 120  # AI 응답 대기
graceful_timeout = 30
keepalive = 5

# Nginx 뒤에서 X-Forwarded-* 헤더를 믿는다 (앱 포트는 밖에 열지 않는다)
forwarded_allow_ips = "*"

# 워커를 주기적으로 재시작한다. 그 워커의 WebSocket·SSE 연결은 이때 끊긴다
max_requests = 1000
max_requests_jitter = 100

# 로깅: accesslog를 지정하지 않아 접속 로그는 남지 않는다(아래 설명). 오류 로그만 표준 출력으로 보낸다
errorlog = "-"
loglevel = "info"

# 보안
limit_request_line = 4096
limit_request_fields = 100
limit_request_field_size = 8190
