#!/usr/bin/env bash
# 第四阶段升级：把数据库从 postgres:16-alpine 迁到带 pgvector 扩展的 pgvector/pgvector:pg16。
#
# 两个镜像的 C 库不同（musl / glibc），中文排序规则不兼容，不能直接复用旧数据目录，
# 因此本脚本走「逻辑备份 → 新镜像建库 → 恢复」。旧数据卷会先完整复制一份保留。
#
#   ./scripts/upgrade-pgvector.sh
#
# 前提：已拉取或离线导入 pgvector/pgvector:pg16 镜像，并已更新到新版 docker-compose.yml。
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a

NEW_IMAGE="${POSTGRES_IMAGE:-pgvector/pgvector:pg16}"
PGUSER_="${POSTGRES_USER:-weimian}"
PGDB_="${POSTGRES_DB:-weimian}"

cid="$(docker compose ps -aq postgres 2>/dev/null || true)"
[ -n "$cid" ] || { echo "没有找到已有的数据库容器，属于全新安装，无需迁移。"; exit 0; }
# 启动的是原有容器（旧镜像），不会按新配置重建
docker compose start postgres >/dev/null
for _ in $(seq 1 60); do
  docker exec "$cid" pg_isready -U "$PGUSER_" -d "$PGDB_" >/dev/null 2>&1 && break
  sleep 2
done

if docker exec "$cid" sh -c 'test -f "$(pg_config --sharedir)/extension/vector.control"' 2>/dev/null; then
  echo "当前数据库已带 pgvector 扩展，无需迁移。直接执行 docker compose up -d 即可。"
  exit 0
fi

volume="$(docker inspect -f '{{range .Mounts}}{{if eq .Destination "/var/lib/postgresql/data"}}{{.Name}}{{end}}{{end}}' "$cid")"
[ -n "$volume" ] || { echo "找不到数据库数据卷"; exit 1; }
docker image inspect "$NEW_IMAGE" >/dev/null 2>&1 || { echo "缺少镜像 $NEW_IMAGE，请先 docker pull 或用离线包导入"; exit 1; }

read -r -p "将迁移数据库（数据卷 $volume）到 $NEW_IMAGE，期间服务停止。确认请输入 yes：" ok
[ "$ok" = "yes" ] || exit 1

STAMP="$(date +%Y%m%d-%H%M%S)"
DIR="backups/pre-pgvector-${STAMP}"
mkdir -p "$DIR"

echo "==> 停止应用服务"
docker compose stop web collab worker api

echo "==> 逻辑备份数据库 → $DIR/db.dump"
docker exec "$cid" pg_dump -U "$PGUSER_" -d "$PGDB_" -Fc > "$DIR/db.dump"
[ -s "$DIR/db.dump" ] || { echo "备份失败"; exit 1; }

echo "==> 停止数据库，复制旧数据卷 → ${volume}_alpine_${STAMP}"
docker compose stop postgres
docker volume create "${volume}_alpine_${STAMP}" >/dev/null
docker run --rm -v "$volume":/from:ro -v "${volume}_alpine_${STAMP}":/to "$NEW_IMAGE" \
  sh -c 'cp -a /from/. /to/'

echo "==> 用新镜像重新初始化数据库"
docker compose rm -f postgres >/dev/null
docker volume rm "$volume" >/dev/null
docker compose up -d postgres
for _ in $(seq 1 60); do
  docker compose exec -T postgres pg_isready -U "$PGUSER_" -d "$PGDB_" >/dev/null 2>&1 && break
  sleep 2
done

echo "==> 恢复数据"
docker compose exec -T postgres pg_restore -U "$PGUSER_" -d "$PGDB_" --no-owner < "$DIR/db.dump"

echo "==> 启动全部服务（api 启动时会执行数据库迁移并启用 vector 扩展）"
docker compose up -d
echo
echo "迁移完成。旧数据卷保留为 ${volume}_alpine_${STAMP}，确认无误后可执行："
echo "  docker volume rm ${volume}_alpine_${STAMP}"
echo "如需回退：把 docker-compose.yml 中 postgres 镜像改回 postgres:16-alpine，并用该数据卷恢复。"
