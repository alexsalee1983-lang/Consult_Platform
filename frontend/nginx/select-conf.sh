#!/bin/sh
# nginx 官方镜像启动前执行 /docker-entrypoint.d/ 下的脚本：按是否挂载了证书选择 HTTP 或 HTTPS 配置。
# 生产环境（APP_ENV=prod）必须用 HTTPS：没有证书时拒绝启动。
# 同时把登录限流阈值（LOGIN_RATE_PER_MIN / LOGIN_RATE_BURST，白盒 W-10，#1310）填进配置；不是正整数拒绝启动。
# NGINX_ETC 只给配置检查测试用（tests/test_nginx_conf.py），容器里默认 /etc/nginx。
set -eu
etc="${NGINX_ETC:-/etc/nginx}"
crt="$etc/tls/server.crt"
key="$etc/tls/server.key"
rate="${LOGIN_RATE_PER_MIN:-20}"
burst="${LOGIN_RATE_BURST:-20}"
for pair in "LOGIN_RATE_PER_MIN=$rate" "LOGIN_RATE_BURST=$burst"; do
    v="${pair#*=}"
    case "$v" in ""|*[!0-9]*|0*) echo "${pair%%=*} 必须是正整数：$v" >&2; exit 1;; esac
done
sed "s|__LOGIN_RATE_BURST__|$burst|" "$etc/sites/app.inc" > "$etc/app.inc"
if [ -s "$crt" ] && [ -s "$key" ]; then
    port="${WEB_TLS_PORT:-443}"
    case "$port" in *[!0-9]*|"") echo "WEB_TLS_PORT 不是端口号：$port" >&2; exit 1;; esac
    suffix=""
    [ "$port" = "443" ] || suffix=":$port"
    sed -e "s|__HTTPS_PORT_SUFFIX__|$suffix|" -e "s|__LOGIN_RATE_PER_MIN__|$rate|" \
        "$etc/sites/https.conf" > "$etc/conf.d/default.conf"
    echo "前端：HTTPS 已启用（证书 $crt，跳转端口 ${port}）"
else
    if [ "${APP_ENV:-dev}" = "prod" ]; then
        echo "生产环境（APP_ENV=prod）必须启用 HTTPS：请把证书放到 TLS_DIR 下的 server.crt 和 server.key（见 .env.example 的 TLS_DIR）" >&2
        exit 1
    fi
    sed "s|__LOGIN_RATE_PER_MIN__|$rate|" "$etc/sites/http.conf" > "$etc/conf.d/default.conf"
    echo "前端：只用 HTTP（没有挂载证书；仅限开发机、测试机）"
fi
echo "前端：登录接口按来源地址限流 每分钟 ${rate} 次、突发 ${burst} 次"
