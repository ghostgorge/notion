#!/usr/bin/env bash
# 在能联网的机器上执行：构建镜像并打包成离线安装包，拷贝到内网服务器后用 offline-install.sh 安装。
#   ./scripts/offline-pack.sh            # 生成 offline/weimian-<版本>.tar.gz
set -euo pipefail
cd "$(dirname "$0")/.."

VERSION="${WEIMIAN_VERSION:-$(date +%Y%m%d)}"
OUT="offline/weimian-${VERSION}"
IMAGES=(pgvector/pgvector:pg16 "weimian/server:${VERSION}" "weimian/worker:${VERSION}" "weimian/web:${VERSION}")

echo "==> 构建镜像（版本 ${VERSION}）"
WEIMIAN_VERSION="$VERSION" docker compose build
docker pull pgvector/pgvector:pg16

rm -rf "$OUT" && mkdir -p "$OUT/scripts" "$OUT/deploy"
echo "==> 导出镜像"
docker save "${IMAGES[@]}" | gzip > "$OUT/images.tar.gz"

cp docker-compose.yml docker-compose.https.yml .env.example README.md "$OUT/"
cp scripts/offline-install.sh scripts/backup.sh scripts/restore.sh scripts/upgrade-pgvector.sh "$OUT/scripts/"
cp -r deploy/nginx "$OUT/deploy/"
mkdir -p "$OUT/deploy/certs" && cp deploy/certs/README.md "$OUT/deploy/certs/"
# 离线环境不再构建，去掉 compose 中的 build 段，直接使用导入的镜像
sed -i.bak '/^    build:/,/^        [A-Z_]*: .*$/d' "$OUT/docker-compose.yml" && rm -f "$OUT/docker-compose.yml.bak"
echo "WEIMIAN_VERSION=${VERSION}" > "$OUT/VERSION"

tar -C offline -czf "offline/weimian-${VERSION}.tar.gz" "weimian-${VERSION}"
rm -rf "$OUT"
echo "==> 完成：offline/weimian-${VERSION}.tar.gz"
