# redis:7-alpine 基于 alpine 3.22，基础镜像里 libssl3/libcrypto3（CVE-2026-124709、CVE-2026-107494）、busybox（CVE-2026-140044）有 HIGH 漏洞。
# Redis 7.x 暂无 alpine3.23 标签，故在官方镜像上升级全部系统包；官方镜像重建后可删除本目录改回 image。
FROM redis:7-alpine
RUN apk upgrade --no-cache
