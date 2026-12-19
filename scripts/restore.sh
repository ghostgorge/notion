#!/usr/bin/env bash
# 从备份恢复（会覆盖当前数据！）
#   ./scripts/restore.sh backups/20260101-020000
set -euo pipefail
cd "$(dirname "$0")/.."

DIR="${1:?用法：$0 <备份目录>}"
[ -f "$DIR/db.dump" ] || { echo "找不到 $DIR/db.dump"; exit 1; }
read -r -p "将用 $DIR 覆盖当前所有数据，确认请输入 yes：" ok
[ "$ok" = "yes" ] || exit 1

set -a; . ./.env; set +a
echo "==> 停止应用服务"
docker compose stop web collab worker api

echo "==> 恢复数据库"
docker compose exec -T postgres pg_restore -U "${POSTGRES_USER:-weimian}" -d "${POSTGRES_DB:-weimian}" --clean --if-exists --no-owner < "$DIR/db.dump"

if [ -f "$DIR/files.tar.gz" ]; then
  echo "==> 恢复文件"
  docker compose run --rm --no-deps -T --entrypoint sh api -c "rm -rf /data/files/* && tar -C /data -xzf -" < "$DIR/files.tar.gz"
fi

docker compose up -d
echo "==> 恢复完成"
