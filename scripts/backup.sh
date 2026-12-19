#!/usr/bin/env bash
# 备份数据库与上传的文件。建议配合 cron 每日执行，例如：
#   0 2 * * * cd /opt/weimian && ./scripts/backup.sh >> backups/backup.log 2>&1
set -euo pipefail
cd "$(dirname "$0")/.."

KEEP_DAYS="${KEEP_DAYS:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"
DIR="backups/${STAMP}"
mkdir -p "$DIR"

set -a; . ./.env; set +a
echo "==> 备份数据库"
docker compose exec -T postgres pg_dump -U "${POSTGRES_USER:-weimian}" -d "${POSTGRES_DB:-weimian}" -Fc > "$DIR/db.dump"

if [ "${STORAGE_DRIVER:-local}" = "local" ]; then
  echo "==> 备份文件"
  docker compose exec -T api tar -C /data -cf - files | gzip > "$DIR/files.tar.gz"
else
  echo "==> 文件保存在 S3 对象存储中，请使用对象存储自身的备份机制"
fi

find backups -mindepth 1 -maxdepth 1 -type d -mtime +"$KEEP_DAYS" -exec rm -rf {} +
echo "==> 备份完成：$DIR（$(du -sh "$DIR" | cut -f1)）"
