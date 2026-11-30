#!/bin/bash
set -euo pipefail

# .env.prod의 값은 compose가 --env-file로 읽습니다
COMPOSE="docker compose --env-file .env.prod -f docker-compose.prod.yml"

# 이미지 빌드
$COMPOSE build

# 마이그레이션
$COMPOSE run --rm app alembic upgrade head

# 서비스 시작
$COMPOSE up -d

# 상태 확인
$COMPOSE ps
