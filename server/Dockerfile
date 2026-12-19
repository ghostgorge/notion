FROM python:3.12-slim

# 内网/国内构建时可指定镜像源，例如：--build-arg PIP_INDEX_URL=https://mirrors.example.com/pypi/simple
ARG PIP_INDEX_URL=https://pypi.org/simple
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_INDEX_URL=${PIP_INDEX_URL}

# 企业内网若有 HTTPS 代理/自签证书，把根证书（*.crt）放到 server/certs/ 目录即可在构建与运行时信任
COPY certs/ /tmp/certs/
RUN if ls /tmp/certs/*.crt >/dev/null 2>&1; then \
      cp /tmp/certs/*.crt /usr/local/share/ca-certificates/ && update-ca-certificates; \
    fi && rm -rf /tmp/certs
ENV PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini docker-entrypoint.sh ./
COPY alembic ./alembic
COPY app ./app

RUN useradd --system --uid 10001 --home /app weimian \
    && mkdir -p /data/files \
    && chown -R weimian /data
USER weimian

EXPOSE 8000 8001
ENTRYPOINT ["sh", "/app/docker-entrypoint.sh"]
CMD ["api"]
