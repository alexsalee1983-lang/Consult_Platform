# grafana/grafana:13.3.2（alpine）基础镜像里 busybox（CVE-2026-140044）、libssl3/libcrypto3（CVE-2026-107494、CVE-2026-124709）有 HIGH 漏洞，
# 上游未重建镜像，故在官方镜像上升级系统包；distroless 变体没有 /bin/sh，compose 的管理员口令检查用不了，所以不换。
# 自带的 loki、mysql 数据源插件含 klauspost/compress 1.20.0（CVE-2026-116591，#1286）；平台只配 prometheus 数据源，
# 这两个插件用不上，直接删掉，不留漏洞文件；zipkin 插件同样用不上，一并删除（#1558，Go 标准库 CVE-2026-97044 等）。
# 官方镜像重建后可删除本目录改回 image（插件删除仍保留）。
FROM grafana/grafana:13.3.2
USER root
RUN apk upgrade --no-cache \
 && rm -rf /usr/share/grafana/data/plugins-bundled/loki /usr/share/grafana/data/plugins-bundled/mysql \
    /usr/share/grafana/data/plugins-bundled/zipkin
USER 472
