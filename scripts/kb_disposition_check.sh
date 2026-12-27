#!/usr/bin/env bash
# #2269 N2：知识在审去向看门狗接统筹群。平台没有 Alertmanager（docs/监控.md），worker 每小时那条“去向停滞”ERROR 只进日志和审计；
# 本脚本在部署机每小时跑一次（仓库根目录），读最近一轮去向审计（kb-disposition-check），有告警就调 KB_DISPOSITION_ALERT_CMD "<一行中文>"。
# 停滞时 worker 已自动触发处理（补排积压回扫、重排知识审核 Agent），这里只负责发群。同一条告警当天只发一次（跨天仍在就再提醒）。
# 告警只含去向名和条数，不含任何条目内容。cron 示例：
#   17 * * * * cd /home/<用户>/Consult_Platform && bash scripts/kb_disposition_check.sh >> ~/kb_disposition_check.log 2>&1
# 配置（环境变量）：KB_DISPOSITION_ALERT_CMD（如 "python3 /home/<用户>/feishu_at_send.py"，留空只打日志）、
#   KB_DISPOSITION_DC（默认 docker compose）、KB_DISPOSITION_STAMP（去重记录，默认 ~/.kb_disposition_alerted）。
set -euo pipefail
cd "$(cd "$(dirname "$0")/.." && pwd)"
read -r -a DC <<< "${KB_DISPOSITION_DC:-docker compose}"
ALERT="${KB_DISPOSITION_ALERT_CMD:-}"
STAMP="${KB_DISPOSITION_STAMP:-$HOME/.kb_disposition_alerted}"
rc=0
out="$("${DC[@]}" exec -T backend python -m app.cli kb-disposition-check 2>/dev/null)" || rc=$?
[ "$rc" -eq 1 ] || { [ "$rc" -eq 0 ] || echo "$(date -Is) 后端连不上（$rc），下小时再查"; exit 0; }
day="$(date +%Y%m%d)"
touch "$STAMP"
while IFS= read -r line; do
  [ -n "$line" ] || continue
  key="$day $(printf '%s' "$line" | tr -d '0-9')"          # 条数变了不算新告警
  grep -qxF "$key" "$STAMP" && continue
  echo "$key" >> "$STAMP"
  echo "$(date -Is) $line"
  if [ -n "$ALERT" ]; then
    # shellcheck disable=SC2086
    $ALERT "$line" || echo "告警命令失败：$ALERT" >&2
  fi
done <<< "$out"
tail -200 "$STAMP" > "$STAMP.tmp" && mv "$STAMP.tmp" "$STAMP"
