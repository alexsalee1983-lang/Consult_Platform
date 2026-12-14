FROM node:20-alpine AS build
WORKDIR /web
# 国内网络可传入镜像源：--build-arg NPM_REGISTRY=https://registry.npmmirror.com
ARG NPM_REGISTRY=https://registry.npmjs.org
COPY package.json package-lock.json ./
# 只按锁文件安装，保证每次构建的依赖版本一致
RUN npm config set registry ${NPM_REGISTRY} && npm ci
COPY . .
# 六期 G12（BS28）：构建号注入前端（import.meta.env.VITE_GIT_SHA），账号菜单显示并与后端 /api/version 比对
ARG GIT_SHA=unknown
ENV VITE_GIT_SHA=${GIT_SHA}
RUN npm run build

FROM nginx:1.30.7-alpine
# 打上基础镜像发布后的系统安全更新（trivy 扫描，docs/安全扫描.md）
RUN apk upgrade --no-cache
# 站点配置：启动时由 select-conf.sh 按是否挂载证书选 HTTP 或 HTTPS（生产必须 HTTPS）
RUN rm -f /etc/nginx/conf.d/default.conf
COPY nginx/app.inc nginx/http.conf nginx/https.conf /etc/nginx/sites/
COPY --chmod=0755 nginx/select-conf.sh /docker-entrypoint.d/40-select-conf.sh
COPY --from=build /web/dist /usr/share/nginx/html
EXPOSE 80 443
