# grafana/grafana:13.3.2（alpine）基础镜像里 busybox（CVE-2026-140044）、libssl3/libcrypto3（CVE-2026-107494、CVE-2026-124709）有 HIGH 漏洞，
# 上游未重建镜像，故在官方镜像上升级系统包；distroless 变体没有 /bin/sh，compose 的管理员口令检查用不了，所以不换。
# 官方镜像重建后可删除本目录改回 image。
FROM grafana/grafana:13.3.2
USER root
RUN apk upgrade --no-cache
USER 472
