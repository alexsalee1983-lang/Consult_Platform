# HTTP 和 HTTPS 两种监听共用的站点配置（由 nginx/select-conf.sh 选一种监听方式后 include 本文件）。
root /usr/share/nginx/html;
client_max_body_size 50m;
server_tokens off;

# 压缩（G11 #1423，走查 R9）：接口 JSON、脚本、样式超过 1KB 就 gzip；内网带宽够，压缩级别取中等省 CPU。
gzip on;
gzip_types application/json application/javascript text/css;
gzip_min_length 1024;
gzip_comp_level 5;
gzip_vary on;

# 安全响应头（等保自查 ②a，docs/等保三级技术控制自查.md）。
# CSP：只加载本站脚本和样式，禁止被嵌入、禁止插件；页面不引用任何外部字体、脚本（内网部署）。
# style-src 不放 'unsafe-inline'（#1393 渗透 ZAP 10055）：React 的 style 属性走 CSSOM 不受 CSP 限制；
# 编辑器（CodeMirror）注入的 <style> 带本次请求的 nonce（$request_id，index.html 里由 sub_filter 填入，见下方）。
add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'nonce-$request_id'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'" always;
add_header X-Content-Type-Options nosniff always;
add_header X-Frame-Options DENY always;
add_header Referrer-Policy same-origin always;
add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=(), usb=()" always;
add_header Cross-Origin-Opener-Policy same-origin always;
# 资源只给本站页面用；页面只加载本站资源（内网部署无跨域子资源），开启 COEP 不影响加载。
add_header Cross-Origin-Resource-Policy same-origin always;
add_header Cross-Origin-Embedder-Policy require-corp always;

# 用 Docker 内置 DNS 每 10 秒重新解析 backend：后端容器重建换了 IP 后，不用重启前端也能连上。
# proxy_pass 写成变量，nginx 才会在运行时按 resolver 解析（写死主机名只在启动时解析一次）。
resolver 127.0.0.11 valid=10s ipv6=off;
set $backend_upstream http://backend:8000;

# 登录按来源限流（限流区 login_per_ip 定义在 http.conf / https.conf 的 http 层）。
# 突发次数由 select-conf.sh 按 LOGIN_RATE_BURST 替换 __LOGIN_RATE_BURST__（#1310）。
location = /api/auth/login {
    limit_req zone=login_per_ip burst=__LOGIN_RATE_BURST__ nodelay;
    proxy_pass $backend_upstream;
    proxy_hide_header X-Content-Type-Options;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
}

location /api/ {
    proxy_pass $backend_upstream;
    proxy_hide_header X-Content-Type-Options;   # 后端直连也加（#1388），这里用 nginx 统一加的那份，不重复
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 180s;
}

location / {
    try_files $uri /index.html;
}

# 打包产物（文件名带内容哈希）一年长缓存（G11 #1423）；index.html、sw.js 不在 /assets 下，照旧不缓存。
# location 里写了 add_header，server 级安全头不再继承，下面逐条重复（tests/test_perf_g11.py 核对与 server 级一致）。
location /assets/ {
    expires 1y;
    add_header Cache-Control "public, immutable" always;
    add_header Content-Security-Policy "default-src 'self'; script-src 'self'; style-src 'self' 'nonce-$request_id'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'" always;
    add_header X-Content-Type-Options nosniff always;
    add_header X-Frame-Options DENY always;
    add_header Referrer-Policy same-origin always;
    add_header Permissions-Policy "camera=(), microphone=(), geolocation=(), payment=(), usb=()" always;
    add_header Cross-Origin-Opener-Policy same-origin always;
    add_header Cross-Origin-Resource-Policy same-origin always;
    add_header Cross-Origin-Embedder-Policy require-corp always;
}

# index.html（含 try_files 回落和 / 的内部跳转）：填入 CSP nonce，且不缓存（nonce 每次请求不同）。
# 这里不能写 add_header，否则 server 级安全头不再继承。
location = /index.html {
    sub_filter __CSP_NONCE__ $request_id;
    sub_filter_once off;
    expires -1;
}
