#!/bin/sh
set -e

case "$1" in
  api)
    # 数据库迁移（幂等），多副本同时执行也安全：Alembic 在事务中加锁
    alembic upgrade head
    exec uvicorn app.main:app --host 0.0.0.0 --port 8000 \
      --workers "${API_WORKERS:-4}" --proxy-headers --forwarded-allow-ips '*' \
      --timeout-keep-alive 30 --no-server-header
    ;;
  collab)
    # 协同服务必须是单进程：同一页面的所有连接需要在同一个进程里合并
    exec uvicorn app.collab:app --host 0.0.0.0 --port 8001 --workers 1 \
      --ws-ping-interval 20 --ws-ping-timeout 20 --ws-max-size 33554432 \
      --proxy-headers --forwarded-allow-ips '*' --no-server-header
    ;;
  migrate)
    exec alembic upgrade head
    ;;
  cli)
    shift
    exec python -m app.cli "$@"
    ;;
  *)
    exec "$@"
    ;;
esac
