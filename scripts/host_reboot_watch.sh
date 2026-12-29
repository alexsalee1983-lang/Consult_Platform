#!/bin/bash
# #2378 宿主重启过频看门狗（运维脚本，跑在 WSL 宿主上，不在后端容器里）。
# cron 每 15 分钟：*/15 * * * * HOST_REBOOT_MAX_BOOTS=1 bash $HOME/cp-kb/scripts/host_reboot_watch.sh >> $HOME/cp-logs/host_reboot_watch.log 2>&1
# 环境变量（都可不设，默认是试用机布局）：
#   HOST_REBOOT_MAX_BOOTS  60 分钟内 boot 次数超过它就告警   默认 1
#   HOST_REBOOT_WINDOW_MIN 统计窗口（分钟）                  默认 60
#   HOST_REBOOT_REPO       要评论的仓库 owner/name           默认 alexsalee1983-lang/Consult_Platform
#   HOST_REBOOT_ISSUE      告警 issue 编号                   默认 2378
#   HOST_REBOOT_GH_DIR     跑 gh 的目录（已登录 gh 的检出）  默认 $HOME/Consult_Knowledge
#   HOST_REBOOT_STATE_DIR  状态与日志目录                    默认 $HOME/cp-logs/host_reboot_watch
# 说明：用 last -x reboot --time-format iso（带年份，跨年不会算错）；同一小时只评论一次。

MAX_BOOTS=${HOST_REBOOT_MAX_BOOTS:-1}
WINDOW_MIN=${HOST_REBOOT_WINDOW_MIN:-60}
REPO=${HOST_REBOOT_REPO:-alexsalee1983-lang/Consult_Platform}
ISSUE=${HOST_REBOOT_ISSUE:-2378}
GH_DIR=${HOST_REBOOT_GH_DIR:-$HOME/Consult_Knowledge}
STATE_DIR=${HOST_REBOOT_STATE_DIR:-$HOME/cp-logs/host_reboot_watch}
DRY_RUN=0
[ "${1:-}" = "--dry-run" ] && DRY_RUN=1

mkdir -p "$STATE_DIR"
LOG=$STATE_DIR/host_reboot_watch.log
LOCK=$STATE_DIR/.lock
STATE=$STATE_DIR/last_posted_hour
exec 9>"$LOCK"
flock -n 9 || { echo "$(date -Iseconds) skip: another run is running" >> "$LOG"; exit 0; }

BOOT_TS=$(last -x reboot --time-format iso 2>/dev/null | awk '$1=="reboot" && $2=="system" && $3=="boot" {print $5}' | head -200)
now=$(date +%s)
since=$(( now - WINDOW_MIN * 60 ))
count=0
latest=""
latest_iso=""
for iso in $BOOT_TS; do
  ts=$(date -d "$iso" +%s 2>/dev/null) || continue
  if [ "$ts" -ge "$since" ] && [ "$ts" -le "$now" ]; then
    count=$(( count + 1 ))
    if [ -z "$latest_iso" ] || [ "$ts" -gt "$latest_iso" ]; then latest_iso=$ts; latest=$iso; fi
  fi
done

echo "$(date -Iseconds) scanned boots=$count window=${WINDOW_MIN}min max=${MAX_BOOTS} latest=${latest:-none}" >> "$LOG"

if [ "$count" -le "$MAX_BOOTS" ]; then exit 0; fi

hour=$(date +%Y-%m-%dT%H)
body="宿主重启过频：${count} 次/${WINDOW_MIN} 分钟，最近一次 ${latest}"
if [ -f "$STATE" ] && [ "$(cat "$STATE" 2>/dev/null)" = "$hour" ]; then
  echo "$(date -Iseconds) suppress: already posted for $hour" >> "$LOG"
  exit 0
fi
if [ "$DRY_RUN" = "1" ]; then
  echo "DRY-RUN would comment on $REPO#$ISSUE: $body (hour=$hour, state=$STATE)"
  exit 0
fi
OUT=$(cd "$GH_DIR" && gh issue comment "$ISSUE" --repo "$REPO" --body "$body" 2>>"$LOG")
RC=$?
URL=$(printf '%s
' "$OUT" | tail -1)
if [ "$RC" -eq 0 ]; then echo "$hour" > "$STATE"; fi
echo "$(date -Iseconds) posted rc=$RC boots=$count $URL" >> "$LOG"
exit "$RC"
