#!/bin/bash
# #2262 试用机回报发送：断网（出口被酒店 Wi-Fi 认证页拦截）时先暂存本地队列，恢复后只补发一条汇总。
# 用法：bash trial_report_send.sh <单号> <消息文本>      （消息为 - 时从标准输入读）
# 流程：消息先追加进队列 → 探测出口 → 不是预期响应就退出（不重试、不刷群）→
#       通畅则把队列按单号取最新一条合成一条汇总，经发送命令发出，成功后清空队列。
# 环境变量（都可不设，默认是试用机布局；本机适配只改这些）：
#   TRIAL_QUEUE_DIR    队列与锁所在目录          默认 $HOME/cp-logs/2262
#   TRIAL_PROBE_URL    探测地址                   默认 https://api.github.com/
#   TRIAL_PROBE_EXPECT 预期响应里必须出现的正则    默认 "current_user_url"
#   TRIAL_PROBE_SEC    探测超时秒数                默认 10
#   TRIAL_SEND_CMD     发送命令（shell 串，经 bash -c 执行），汇总正文从标准输入给  默认 gh issue comment 2262 --repo alexsalee1983-lang/Consult_Platform --body-file -
#                      （发飞书群则换成 feishu_at_send.py 的调用）
# 同一时刻只跑一份（flock）；第二份直接退出，消息已在队列里，由持锁的一份或下次补发。
set -u
Q=${TRIAL_QUEUE_DIR:-$HOME/cp-logs/2262}
URL=${TRIAL_PROBE_URL:-https://api.github.com/}
EXPECT=${TRIAL_PROBE_EXPECT:-\"current_user_url\"}
SEC=${TRIAL_PROBE_SEC:-10}
SEND=${TRIAL_SEND_CMD:-gh issue comment 2262 --repo alexsalee1983-lang/Consult_Platform --body-file -}
KEY=${1:?用法：trial_report_send.sh <单号> <消息文本|->}
MSG=${2:?用法：trial_report_send.sh <单号> <消息文本|->}
[ "$MSG" = "-" ] && MSG=$(cat)
QF=$Q/queue.tsv
LOG=$Q/trial_report_send.log
mkdir -p "$Q"
log() { echo "$(date -Iseconds) $*" >> "$LOG"; }

# 队列一行：时间<TAB>单号<TAB>消息（换行转成字面 \n）。先入队再抢锁，保证第二份退出时消息不丢。
# 转义：反斜杠→\\，换行→\n，TAB→\t，CR→\r；汇总时还原。
bs='\'; esc=${MSG//"$bs"/"$bs$bs"}; esc=${esc//$'\n'/\\n}; esc=${esc//$'\t'/\\t}; esc=${esc//$'\r'/\\r}
line=$(printf '%s\t%s\t%s' "$(date +%Y-%m-%dT%H:%M:%S%z)" "$KEY" "$esc")
exec 8>>"$Q/.queue.append.lock"; flock 8; printf '%s\n' "$line" >> "$QF"; flock -u 8

exec 9>"$Q/.send.lock"
flock -n 9 || { log "skip: another sender is running, queued $KEY"; exit 0; }

body=$(curl -sS -m "$SEC" -L "$URL" 2>/dev/null | head -c 20000)
if ! printf '%s' "$body" | grep -Eq -- "$EXPECT"; then
  log "offline: probe not expected response, queue=$(wc -l < "$QF") lines"
  exit 0
fi

# 汇总：每单取最新一条（按入队顺序，后者覆盖前者）
SUM=$Q/.summary.$$
trap 'rm -f "$SUM"' EXIT
n=$(wc -l < "$QF")
awk -F'\t' '
  function unesc(t,   o, i, ch, nx) { o = ""
    for (i = 1; i <= length(t); i++) { ch = substr(t, i, 1)
      if (ch == "\\" && i < length(t)) { nx = substr(t, ++i, 1)
        o = o (nx == "n" ? "\n" : nx == "t" ? "\t" : nx == "r" ? "\r" : nx) } else o = o ch }
    return o }
  { if (!($2 in last)) order[++c]=$2; last[$2]=$1 " " $3 }
  END { for (i=1;i<=c;i++) print "- " order[i] "：" unesc(last[order[i]]) }' "$QF" > "$SUM.body"
{ echo "试用机回报补发汇总（队列 $n 条，每单取最新结论）"; cat "$SUM.body"; } > "$SUM"
rm -f "$SUM.body"
if bash -c "$SEND" < "$SUM" >> "$LOG" 2>&1; then
  # 只删已汇总的前 n 行，期间新入队的保留
  flock 8   # 与入队同锁，清队列期间入队的消息不丢
  tail -n +"$((n + 1))" "$QF" > "$QF.tmp" && mv "$QF.tmp" "$QF"
  flock -u 8
  log "sent summary of $n queued lines"
else
  log "send failed, queue kept ($n lines)"
  exit 1
fi
