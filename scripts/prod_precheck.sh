#!/usr/bin/env bash
# 生产服务器配套检查（六期 #2600，#1228 X3；部署手册第七节 6～9、11、15 项的只读探测）。
# 只读：不改系统、不改 .env、不写审计；只输出“项 ok|no 说明”，不打印 .env 内容或密钥值。
#   bash scripts/prod_precheck.sh [--env-file .env] [--backup-dir /srv/backups/consult-platform] [--cert <证书.pem>]
# 探测不到（非 Linux、无 root、无对应命令）一律判 no（须人工确认），不猜 ok。退出码 = no 的项数。
set -u
ENV_FILE=.env
BACKUP_ROOT="${BACKUP_DIR:-/srv/backups/consult-platform}"
CERT="${PRECHECK_CERT:-}"
while [ $# -gt 0 ]; do
  [ "$#" -ge 2 ] || { echo "缺少参数：$1" >&2; exit 64; }
  case "$1" in
    --env-file) ENV_FILE="$2" ;;
    --backup-dir) BACKUP_ROOT="$2" ;;
    --cert) CERT="$2" ;;
    *) echo "未知参数：$1" >&2; exit 64 ;;
  esac
  shift 2
done
NO=0
row() { printf '%-14s %-3s %s\n' "$1" "$2" "$3"; [ "$2" = ok ] || NO=$((NO+1)); }
have() { command -v "$1" >/dev/null 2>&1; }
envval() { grep -E "^$1=" "$ENV_FILE" 2>/dev/null | tail -1 | cut -d= -f2- | tr -d '"' | tr -d "'" | tr -d '[:space:]'; }

# CA 证书：给了证书文件则判“非自签”（颁发者 ≠ 主体）；没给则 no
if [ -n "$CERT" ] && [ -r "$CERT" ] && have openssl; then
  iss=$(openssl x509 -in "$CERT" -noout -issuer 2>/dev/null | sed 's/^issuer=//')
  sub=$(openssl x509 -in "$CERT" -noout -subject 2>/dev/null | sed 's/^subject=//')
  if [ -n "$iss" ] && [ "$iss" != "$sub" ]; then row CA证书 ok "非自签"; else row CA证书 no "自签或无法解析，须公司 CA 签发"; fi
else row CA证书 no "未给 --cert 或不可读，须人工确认"; fi

# 防火墙
if have ufw && ufw status 2>/dev/null | grep -qi "Status: active"; then row 防火墙 ok "ufw 已启用"
elif have firewall-cmd && firewall-cmd --state 2>/dev/null | grep -q running; then row 防火墙 ok "firewalld 运行中"
elif have nft && nft list ruleset 2>/dev/null | grep -q "chain"; then row 防火墙 ok "nftables 有规则"
else row 防火墙 no "未探测到启用的防火墙（须人工确认入站仅 443/80/堡垒机 22）"; fi

# 磁盘加密
if have lsblk && lsblk -no TYPE 2>/dev/null | grep -q crypt; then row 磁盘加密 ok "存在 crypt 设备"
else row 磁盘加密 no "未发现 crypt 设备（须人工确认）"; fi

# NTP
if have timedatectl && [ "$(timedatectl show -p NTPSynchronized --value 2>/dev/null)" = yes ]; then row NTP ok "已同步"
else row NTP no "未同步或无法探测"; fi

# 监控
if have docker && docker compose ps 2>/dev/null | grep -Eqi "prometheus|alertmanager"; then row 监控 ok "监控容器在跑"
else row 监控 no "未发现监控容器（docs/监控.md）"; fi

# 备份 cron 与最近备份、恢复演练记录
if { crontab -l 2>/dev/null; cat /etc/cron.d/* /etc/crontab 2>/dev/null; } | grep -v '^#' | grep -q "backup.sh"; then row 备份cron ok "已配置"
else row 备份cron no "未发现 backup.sh 的 cron"; fi
if [ -d "$BACKUP_ROOT" ] && [ -n "$(find "$BACKUP_ROOT" -mindepth 1 -maxdepth 1 -mtime -2 2>/dev/null | head -1)" ]; then row 最近备份 ok "2 天内有备份"
else row 最近备份 no "$BACKUP_ROOT 下 2 天内无备份"; fi
if [ -d "$BACKUP_ROOT" ] && [ -n "$(find "$BACKUP_ROOT" -maxdepth 2 -iname '*drill*' -mtime -92 2>/dev/null | head -1)" ]; then row 恢复演练 ok "92 天内有演练记录"
else row 恢复演练 no "未发现 92 天内演练记录（restore_drill.sh，每季度）"; fi

# 密钥离线：只能核对 .env 不含口令明文文件被误放仓库；是否离线保存须负责人确认
row 密钥离线 no "须负责人确认 KMS 主密钥、TOTP_KEYS、backup.pass 已离线保存（脚本不能判定）"

# .env 三项
[ "$(envval LLM_EXTERNAL)" = false ] && row LLM_EXTERNAL ok "false" || row LLM_EXTERNAL no "生产必须 false"
[ "$(envval COOKIE_SECURE)" = true ] && row COOKIE_SECURE ok "true" || row COOKIE_SECURE no "生产必须 true"
cd_=$(envval KB_CANDIDATE_DAYS)
[ "$cd_" = 0 ] && row KB_CANDIDATE_DAYS ok "0" || row KB_CANDIDATE_DAYS no "生产须为 0（部署手册 15 项）"
exit "$NO"
