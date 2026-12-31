#!/bin/bash
# #1722 采样回帖（#2182 收进仓库）：把 kb_rate.log 最新 8 行贴到 issue，不贴文件开头。
# cron 每 2 小时：0 */2 * * * bash $HOME/consult_platform_m1/scripts/kb_rate_post.sh
# 环境变量（都可不设，默认是试用机布局）：
#   KB_RATE_LOG_DIR   kb_rate.log 所在目录          默认 $HOME/cp-logs/1722
#   KB_RATE_REPO      要评论的仓库 owner/name       默认 alexsalee1983-lang/Consult_Platform
#   KB_RATE_ISSUE     issue 编号                     默认 1722
#   KB_RATE_GH_DIR    跑 gh 的目录（已登录 gh 的检出）默认 $HOME/Consult_Knowledge
#   KB_RATE_STALE_MIN 最新一行超过多少分钟算断流     默认 45
# 断流（日志缺失、最新一行过旧、最新一行是 probe_error）时贴一行“采样断流”告警，不再静默跳过或重复贴旧数据。
L=${KB_RATE_LOG_DIR:-$HOME/cp-logs/1722}
REPO=${KB_RATE_REPO:-alexsalee1983-lang/Consult_Platform}
ISSUE=${KB_RATE_ISSUE:-1722}
GH_DIR=${KB_RATE_GH_DIR:-$HOME/Consult_Knowledge}
STALE_MIN=${KB_RATE_STALE_MIN:-45}
LOCK=$L/.kb_rate_post.lock
LOG=$L/kb_rate_post.log
mkdir -p "$L"
exec 9>"$LOCK"
flock -n 9 || { echo "$(date -Iseconds) skip: another post is running" >> "$LOG"; exit 0; }
BODY_FILE=$L/.kb_rate_post_body.$$
trap 'rm -f "$BODY_FILE"' EXIT

warn=""
if [ ! -s "$L/kb_rate.log" ]; then
  warn="kb_rate.log 缺失或为空"
  : > "$BODY_FILE"
else
  tail -n 8 "$L/kb_rate.log" > "$BODY_FILE"
  # 只允许数字行和 probe_error 行（#2349 起探针报 published_24h 等终态口径；切换当天日志尾部仍可能有旧 handled15m 行；#2514 起行尾加 return_stuck）
  if grep -Evq '^[0-9T:+-]+ (in_review=[0-9]+ published=[0-9]+ manual_open=[0-9]+ (handled15m=[0-9]+|published_24h=[0-9]+ rejected_24h=[0-9]+ resubmitted_24h=[0-9]+ candidate=[0-9]+ sample_pending=[0-9]+( return_stuck=[01] return_stuck_h=[0-9]+)?)|probe_error out_len=[0-9]+)$' "$BODY_FILE"; then
    echo "$(date -Iseconds) skip: unexpected content" >> "$LOG"; exit 0
  fi
  last=$(tail -n 1 "$BODY_FILE")
  last_ts=$(date -d "$(echo "$last" | cut -d' ' -f1 | sed -E 's/([+-][0-9]{2})([0-9]{2})$/\1:\2/')" +%s 2>/dev/null || echo 0)
  age_min=$(( ($(date +%s) - last_ts) / 60 ))
  if [ "$age_min" -gt "$STALE_MIN" ]; then
    warn="最新一行是 ${age_min} 分钟前"
  elif echo "$last" | grep -q probe_error; then
    warn="最新一次探针失败（probe_error）"
  fi
fi
if [ -n "$warn" ]; then
  { echo "⚠ 采样断流：$warn，请查 kb_rate_probe.sh 与 cron。"; echo; cat "$BODY_FILE"; } > "$BODY_FILE.w" && mv "$BODY_FILE.w" "$BODY_FILE"
fi
URL=$(set -o pipefail; cd "$GH_DIR" && gh issue comment "$ISSUE" --repo "$REPO" --body-file - < "$BODY_FILE" 2>>"$LOG" | tail -1)
RC=$?
echo "$(date -Iseconds) posted rc=$RC warn=${warn:+1} $URL" >> "$LOG"
exit "$RC"
