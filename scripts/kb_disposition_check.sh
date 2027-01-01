#!/usr/bin/env bash
# #2269 N2：知识在审去向看门狗接统筹群。平台没有 Alertmanager（docs/监控.md），worker 每小时那条“去向停滞”ERROR 只进日志和审计；
# 本脚本在部署机每小时跑一次（仓库根目录），读最近一轮去向审计（kb-disposition-check），有告警就调 KB_DISPOSITION_ALERT_CMD "<一行中文>"。
# 停滞时 worker 已自动触发处理（补排积压回扫、重排知识审核 Agent），这里只负责发群。同一条告警当天只发一次（跨天仍在就再提醒）。
# 告警只含去向名和条数，不含任何条目内容。cron 示例：
#   17 * * * * cd /home/<用户>/Consult_Platform && bash scripts/kb_disposition_check.sh >> ~/kb_disposition_check.log 2>&1
# 配置（环境变量）：KB_DISPOSITION_ALERT_CMD（如 "python3 /home/<用户>/feishu_at_send.py"，留空只打日志）、
#   KB_DISPOSITION_DC（默认 docker compose）、KB_DISPOSITION_STAMP（去重记录，默认 ~/.kb_disposition_alerted）。
# #2300：每天本机时间 KB_DISPOSITION_OWNER_HOUR 点（默认 9）后的第一轮，把须人担责的人工卡最老 10 条（kb-disposition-owner）
#   整段调 KB_DISPOSITION_OWNER_CMD "<一段中文>" 推负责人（留空用 KB_DISPOSITION_ALERT_CMD，都空只打日志）；当天只推一次。
set -euo pipefail
cd "$(cd "$(dirname "$0")/.." && pwd)"
read -r -a DC <<< "${KB_DISPOSITION_DC:-docker compose}"
ALERT="${KB_DISPOSITION_ALERT_CMD:-}"
STAMP="${KB_DISPOSITION_STAMP:-$HOME/.kb_disposition_alerted}"
day="$(date +%Y%m%d)"
touch "$STAMP"
OWNER="${KB_DISPOSITION_OWNER_CMD:-$ALERT}"
if [ "$(date +%-H)" -ge "${KB_DISPOSITION_OWNER_HOUR:-9}" ] && ! grep -qxF "$day owner" "$STAMP"; then
  orc=0
  msg="$("${DC[@]}" exec -T backend python -m app.cli kb-disposition-owner 2>/dev/null)" || orc=$?
  if [ "$orc" -eq 1 ] && [[ "$msg" != 知识人工卡须人担责* ]]; then
    echo "$(date -Is) 推负责人取数出错（后端报错或连不上），不记已推，下小时再试；#2598" >&2
  elif [ "$orc" -eq 1 ]; then
    echo "$day owner" >> "$STAMP"
    echo "$(date -Is) 推负责人：$(printf '%s' "$msg" | head -1)"
    if [ -n "$OWNER" ]; then
      # shellcheck disable=SC2086
      $OWNER "$msg" || echo "推负责人命令失败：$OWNER" >&2
    fi
  elif [ "$orc" -eq 0 ]; then
    echo "$day owner" >> "$STAMP"                          # 没有须人担责的：今天不再查
  fi
fi
rc=0
out="$("${DC[@]}" exec -T backend python -m app.cli kb-disposition-check 2>/dev/null)" || rc=$?
[ "$rc" -eq 1 ] || { [ "$rc" -eq 0 ] || echo "$(date -Is) 后端连不上（$rc），下小时再查"; exit 0; }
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
