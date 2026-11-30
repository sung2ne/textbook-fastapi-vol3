#!/bin/bash
set -euo pipefail
umask 077

DATE=$(date +%Y%m%d_%H%M%S)
BACKUP_DIR=/backups
FILE="$BACKUP_DIR/shop_$DATE.sql"

mkdir -p "$BACKUP_DIR"

# 백업 (실패하면 빈 파일을 지우고 멈춥니다. 오래된 백업도 지우지 않습니다)
if ! docker exec shop-db pg_dump -U shop shop > "$FILE"; then
    rm -f "$FILE"
    echo "백업 실패" >&2
    exit 1
fi

# 7일 이상 된 백업 삭제
find "$BACKUP_DIR" -name "shop_*.sql" -mtime +7 -delete

echo "백업 완료: shop_$DATE.sql"
