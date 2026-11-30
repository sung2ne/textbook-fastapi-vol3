#!/bin/bash
set -euo pipefail

# 프로젝트 폴더(이 스크립트가 있는 곳)로 이동
cd "$(dirname "$0")"

COMPOSE="docker compose --env-file .env.prod -f docker-compose.prod.yml"

# 중간에 실패해도 Nginx는 다시 시작
trap '$COMPOSE start nginx' EXIT

# Nginx 중지 (certbot --standalone이 80 포트를 써야 합니다)
$COMPOSE stop nginx

# 인증서 갱신
certbot renew

# 갱신된 인증서를 ssl/로 복사
cp -L /etc/letsencrypt/live/shop.example.com/fullchain.pem ssl/
cp -L /etc/letsencrypt/live/shop.example.com/privkey.pem ssl/
chmod 600 ssl/privkey.pem
