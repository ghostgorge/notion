#!/usr/bin/env bash
# PITR 基础备份（需要启用 docker-compose.pitr.yml）。建议每天执行一次：
#   30 1 * * * cd /opt/weimian && ./scripts/pitr-basebackup.sh >> backups/pitr.log 2>&1
# 保留最近 KEEP 份基础备份（默认 7），并清理更早的、恢复用不到的 WAL 归档。
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
KEEP="${KEEP:-7}"
STAMP="$(date +%Y%m%d-%H%M%S)"
PG_USER="${POSTGRES_USER:-weimian}"

archive_mode=$(docker compose exec -T postgres psql -U "$PG_USER" -d postgres -Atc "show archive_mode")
if [ "$archive_mode" != "on" ]; then
  echo "未启用 WAL 归档：请在 .env 的 COMPOSE_FILE 中加入 docker-compose.pitr.yml 后执行 docker compose up -d postgres" >&2
  exit 1
fi

echo "==> 基础备份 ${STAMP}"
docker compose exec -T postgres sh -ec "
  pg_basebackup -U '$PG_USER' -D /pitr/base/$STAMP -Ft -z -X none -c fast --label=weimian-$STAMP
  # 记录本次备份对应的 WAL 起点，清理时使用
  ls -t /pitr/wal/*.backup | head -1 | xargs -n1 basename > /pitr/base/$STAMP/WAL_START
  echo '$(date -Iseconds)' > /pitr/base/$STAMP/CREATED_AT
"

echo "==> 清理旧备份（保留 ${KEEP} 份）"
docker compose exec -T postgres sh -ec "
  cd /pitr/base
  ls -1d */ 2>/dev/null | sed 's#/##' | sort | head -n -$KEEP | xargs -r rm -rf
  oldest=\$(ls -1d */ | sed 's#/##' | sort | head -1)
  if [ -n \"\$oldest\" ] && [ -s \"\$oldest/WAL_START\" ]; then
    pg_archivecleanup /pitr/wal \"\$(cat \$oldest/WAL_START)\"
  fi
  echo \"基础备份：\$(ls -1d */ | wc -l) 份；WAL 归档：\$(ls /pitr/wal | wc -l) 个文件，\$(du -sh /pitr | cut -f1)\"
"
