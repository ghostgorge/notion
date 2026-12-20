FROM node:22-alpine AS build
ARG NPM_REGISTRY=https://registry.npmjs.org
# 企业内网若有 HTTPS 代理/自签证书，把根证书（*.crt）放到 web/certs/ 目录
COPY certs/ /tmp/certs/
RUN cat /tmp/certs/*.crt > /tmp/extra-ca.pem 2>/dev/null || true
ENV NODE_EXTRA_CA_CERTS=/tmp/extra-ca.pem
WORKDIR /src
COPY package.json package-lock.json ./
RUN npm ci --registry=${NPM_REGISTRY}
COPY . .
RUN npm run build

FROM nginx:1.28-alpine
COPY nginx.conf /etc/nginx/templates/default.conf.template
COPY nginx/ /etc/nginx/snippets/
COPY --from=build /src/dist /usr/share/nginx/html
ENV MAX_UPLOAD_MB=200
EXPOSE 80
