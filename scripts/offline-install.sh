#!/usr/bin/env bash
# 在内网服务器上执行（无需联网）：导入镜像并启动服务。
#   tar xzf weimian-<版本>.tar.gz && cd weimian-<版本> && ./scripts/offline-install.sh
set -euo pipefail
cd "$(dirname "$0")/.."

command -v docker >/dev/null || { echo "未检测到 Docker，请先安装 Docker 20.10+ 与 Compose 插件"; exit 1; }
docker compose version >/dev/null || { echo "未检测到 docker compose 插件"; exit 1; }

echo "==> 导入镜像"
gunzip -c images.tar.gz | docker load

if [ ! -f .env ]; then
  cp .env.example .env
  # 自动生成随机密钥与数据库密码
  rand() { head -c 48 /dev/urandom | od -An -tx1 | tr -d ' \n' | head -c "$1"; }
  sed -i "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$(rand 32)/" .env
  sed -i "s/^SECRET_KEY=.*/SECRET_KEY=$(rand 64)/" .env
  ADMIN_PW="$(rand 16)"
  sed -i "s/^ADMIN_PASSWORD=.*/ADMIN_PASSWORD=${ADMIN_PW}/" .env
  echo "==> 已生成 .env：初始管理员 $(grep ^ADMIN_EMAIL .env | cut -d= -f2)，密码 ${ADMIN_PW}"
  echo "    请登录后立即修改密码；如需更改管理员邮箱，请先编辑 .env 再重新执行本脚本。"
fi

# 每次安装/升级都切换到安装包对应的镜像版本
sed -i "s/^WEIMIAN_VERSION=.*/$(cat VERSION)/" .env

# 从第三阶段及更早版本升级：数据库需从 postgres:16-alpine 迁到带 pgvector 的镜像
if [ -n "$(docker compose ps -aq postgres 2>/dev/null || true)" ]; then
  img="$(docker inspect -f '{{.Config.Image}}' "$(docker compose ps -aq postgres)")"
  if [ "$img" = "postgres:16-alpine" ]; then
    echo "==> 检测到旧版数据库镜像（$img），先执行数据库迁移"
    ./scripts/upgrade-pgvector.sh
  fi
fi

docker compose up -d
echo "==> 启动完成，访问 http://<本机 IP>:$(grep ^HTTP_PORT .env | cut -d= -f2)"
