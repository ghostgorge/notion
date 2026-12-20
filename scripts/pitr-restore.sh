#!/usr/bin/env bash
# 把数据库恢复到指定时刻（需要启用 docker-compose.pitr.yml 并已有基础备份）。
#
#   ./scripts/pitr-restore.sh "2026-12-20 10:30:00"          # 恢复到该时刻（服务器时区）
#   ./scripts/pitr-restore.sh latest                         # 恢复到归档中的最新状态（例如换新服务器）
#   YES=1 ./scripts/pitr-restore.sh ...                       # 不再询问确认（脚本化使用）
#
# 过程：停止服务 → 当前数据目录打包留存到 PITR_DIR/before-restore-*.tar.gz → 解开最近一份早于目标时刻的
# 基础备份 → 重放 WAL 到目标时刻 → 启动全部服务 → 立即做一次新的基础备份。
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
TARGET="${1:?用法：$0 \"YYYY-MM-DD HH:MM:SS\" | latest}"
TZ_NAME="${TZ:-Asia/Shanghai}"
STAMP="$(date +%Y%m%d-%H%M%S)"

if [ "$TARGET" = "latest" ]; then
  target_epoch=$(date +%s)
else
  target_epoch=$(TZ="$TZ_NAME" date -d "$TARGET" +%s)
fi

# 选择早于目标时刻的最近一份基础备份
BASE=""
for dir in $(docker compose run --rm --no-deps -T --entrypoint sh postgres -c 'ls -1 /pitr/base 2>/dev/null' </dev/null 2>/dev/null | sort -r); do
  created=$(docker compose run --rm --no-deps -T --entrypoint cat postgres "/pitr/base/$dir/CREATED_AT" </dev/null 2>/dev/null || true)
  [ -n "$created" ] || continue
  if [ "$(date -d "$created" +%s)" -le "$target_epoch" ]; then BASE="$dir"; break; fi
done
[ -n "$BASE" ] || { echo "没有早于 ${TARGET} 的基础备份" >&2; exit 1; }
echo "==> 使用基础备份 ${BASE}，恢复到 ${TARGET}"
if [ "${YES:-}" != "1" ]; then
  read -r -p "将停止服务并替换当前数据库（当前数据会先打包留存），继续？[y/N] " yes || true
  [ "${yes:-}" = "y" ] || [ "${yes:-}" = "Y" ] || { echo "已取消"; exit 1; }
fi

docker compose stop web api collab worker postgres

if [ "$TARGET" = "latest" ]; then
  target_conf=""
else
  target_conf="recovery_target_time = '${TARGET} ${TZ_NAME}'"
fi
docker compose run --rm --no-deps -T --entrypoint sh postgres -ec "
  cd /var/lib/postgresql/data
  echo '  留存当前数据：/pitr/before-restore-${STAMP}.tar.gz'
  tar -czf /pitr/before-restore-${STAMP}.tar.gz .
  find . -mindepth 1 -delete
  tar -xzf /pitr/base/${BASE}/base.tar.gz
  rm -rf pg_wal/* && mkdir -p pg_wal/archive_status
  cat >> postgresql.auto.conf <<CONF
# 时间点恢复（${STAMP}）
restore_command = 'cp /pitr/wal/%f %p'
${target_conf}
recovery_target_action = 'promote'
CONF
  touch recovery.signal
  chown -R postgres:postgres . && chmod 700 .
"

echo "==> 启动数据库并重放日志"
docker compose up -d postgres
for _ in $(seq 1 120); do
  state=$(docker compose exec -T postgres psql -U "${POSTGRES_USER:-weimian}" -d postgres -Atc "select pg_is_in_recovery()" 2>/dev/null || true)
  [ "$state" = "f" ] && break
  sleep 2
done
[ "$state" = "f" ] || { echo "恢复未完成，请查看 docker compose logs postgres" >&2; exit 1; }

# 恢复参数只用一次：从配置中移除，避免以后重启时再次触发
docker compose exec -T postgres sh -ec "sed -i '/^# 时间点恢复/,/^recovery_target_action/d' /var/lib/postgresql/data/postgresql.auto.conf"
docker compose up -d
echo "==> 恢复完成。为新的时间线做一次基础备份"
./scripts/pitr-basebackup.sh
