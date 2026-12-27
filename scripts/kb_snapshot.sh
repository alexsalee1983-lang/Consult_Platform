#!/usr/bin/env bash
# 试用机每日知识快照（决策记录 2026-11-25：知识正本在平台知识区，资料仓存每日快照作异地备份与迁生产底稿；#2095 由资料仓
# ops/kb_snapshot.sh 迁入代码仓）。在平台仓库根目录执行（cron 示例见 scripts/kb_snapshot.env.example）：
#   bash scripts/kb_snapshot.sh
#   bash scripts/kb_snapshot.sh --check   # #2181 每小时：超过 26 小时没成功（如关机错过 cron）就发群并补跑一次
# 流程：kb-export --include-company 导出到后端容器 /tmp → 容器里打 tar 流式取出（#1391 起 /tmp 是内存盘，docker compose cp
#   读不到 tmpfs 挂载，12-14 起快照因此天天失败）→ 在资料仓上游最新提交上的临时工作树里替换 exports/trial-snapshot/ → 推送。
#   不碰部署机资料仓的工作区和本地分支（#1856 只读只拉取）；被别人抢先推送就重取上游重做（最多 3 次）。
# 每次结果都记审计（kb-snapshot-record：kb.snapshot.ok 带条数 / kb.snapshot.fail 带阶段，不记文件名和内容），指标
#   cp_kb_snapshot_last_timestamp_seconds 进 Prometheus 告警；每次失败（连续 1 次即发）另调 KB_SNAPSHOT_ALERT_CMD "<一行中文>" 发统筹群。
# 配置：环境变量或 scripts/kb_snapshot.env（不进仓库，照 scripts/kb_snapshot.env.example 填写）。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
ENV_FILE="${KB_SNAPSHOT_ENV:-$ROOT/scripts/kb_snapshot.env}"
# shellcheck disable=SC1090
[ -f "$ENV_FILE" ] && . "$ENV_FILE"
: "${KB_REPO:?要设 KB_REPO（部署机资料仓路径）}" "${KB_EXPORT_AS:?要设 KB_EXPORT_AS（知识专家或知识管理员账号）}"
SUBDIR="${KB_SNAPSHOT_SUBDIR:-exports/trial-snapshot}"
read -r -a DC <<< "${KB_SNAPSHOT_DC:-docker compose}"
ALERT="${KB_SNAPSHOT_ALERT_CMD:-}"
be() { "${DC[@]}" exec -T backend "$@"; }
say() {  # 发统筹群（没配只记日志）
  if [ -n "$ALERT" ]; then
    # shellcheck disable=SC2086
    $ALERT "$1" || echo "告警命令失败：$ALERT" >&2
  else
    echo "没配 KB_SNAPSHOT_ALERT_CMD，只记审计" >&2
  fi
}

# #2181：平台没有 Alertmanager（docs/监控.md），Prometheus 的“超过 26 小时”规则只在看板上亮、到不了群。
# 每小时 --check：上次成功超过门槛就发群并补跑一次；同一段停摆（上次成功时间不变）只报一次、只补跑一次，
# 之后照旧靠每日 cron 与失败告警。后端连不上（如刚开机）或从没成功过：不报，下小时再查。
if [ "${1:-}" = --check ]; then
  STAMP="${KB_SNAPSHOT_STALE_STAMP:-$HOME/.kb_snapshot_stale}"
  last="$(be python -m app.cli kb-snapshot-last-ok 2>/dev/null | tail -1)" || { echo "$(date -Is) 后端连不上，下小时再查"; exit 0; }
  case "$last" in ''|*[!0-9]*|0) exit 0;; esac
  age=$(( $(date +%s) - last ))
  [ "$age" -gt "${KB_SNAPSHOT_STALE_SECONDS:-93600}" ] || exit 0
  [ "$(cat "$STAMP" 2>/dev/null || true)" != "$last" ] || exit 0
  echo "$last" > "$STAMP"
  when="$(date -d "@$last" '+%m-%d %H:%M' 2>/dev/null || echo "$last")"
  say "知识快照超过 26 小时没有成功（上次成功 $when，已停 $((age / 3600)) 小时），已自动补跑一次；#2181"
  echo "$(date -Is) 停 $((age / 3600)) 小时，补跑"
fi

exec 9>"${KB_SNAPSHOT_LOCK:-/tmp/kb_snapshot.lock}"
if command -v flock >/dev/null && ! flock -n 9; then echo "$(date -Is) 上一次还在跑，跳过"; exit 0; fi

D="$(date +%Y%m%d)"; IN="/tmp/kb-snap-$D"
WORK="$(mktemp -d)"; WT="$WORK/wt"
cleanup() {
  git -C "$KB_REPO" worktree remove --force "$WT" >/dev/null 2>&1 || true
  rm -rf "$WORK"; be rm -rf "$IN" >/dev/null 2>&1 || true
}
trap cleanup EXIT

fail() {  # <阶段> <原因>
  local msg="知识快照失败（阶段 $1，快照 $D）；原因看试用机 kb_snapshot 日志，#2095"   # 告警只发阶段+日期，原因细节只写本地日志
  echo "$(date -Is) $msg｜$2" >&2
  be python -m app.cli kb-snapshot-record --state fail --stage "$1" >/dev/null 2>&1 || echo "失败审计没记上（后端不可用？），只靠告警命令" >&2
  say "$msg"
  exit 2
}

case "/$SUBDIR/" in
  //*|*/../*|*/./*) fail config "KB_SNAPSHOT_SUBDIR 不得为绝对路径或含 ..、.：$SUBDIR";;
esac
[ -n "$SUBDIR" ] || fail config "KB_SNAPSHOT_SUBDIR 为空"

# 1. 导出（容器内）
be rm -rf "$IN" >/dev/null 2>&1 || true
out="$(be python -m app.cli kb-export "$IN" --as "$KB_EXPORT_AS" --include-company 2>&1)" || fail export "kb-export 退出非零：$(printf '%s' "$out" | tail -1)"
count="$(printf '%s\n' "$out" | sed -n 's/^导出 \([0-9]*\) 条.*/\1/p' | tail -1)"
[ -n "$count" ] || fail export "kb-export 输出里没有条数"

# 2. 流式取出（不用 docker compose cp：读不到 tmpfs）
mkdir -p "$WORK/out"
be tar -C "$IN" -cf - . | tar -xf - -C "$WORK/out" || fail copy "容器内导出目录取不出"
[ -n "$(ls -A "$WORK/out")" ] || fail copy "取出的导出目录为空"
{ echo "快照日期 $D"; printf '%s\n' "$out" | tail -5; } > "$WORK/说明.txt"

# 3. 在上游最新提交上替换快照目录并推送
pushed=""
for _ in 1 2 3; do
  git -C "$KB_REPO" fetch -q origin || fail push "资料仓 fetch 失败"
  up="$(git -C "$KB_REPO" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null || echo origin/main)"
  git -C "$KB_REPO" worktree remove --force "$WT" >/dev/null 2>&1 || true
  git -C "$KB_REPO" worktree add -q --detach "$WT" "$up" >/dev/null 2>&1 || fail push "临时工作树建不起来"
  rm -rf "${WT:?}/$SUBDIR"; mkdir -p "$WT/$SUBDIR"
  cp -R "$WORK/out/." "$WT/$SUBDIR/"
  git -C "$WT" add -A "$SUBDIR"
  if git -C "$WT" diff --cached --quiet -- "$SUBDIR" ":(exclude)$SUBDIR/导出说明.txt"; then   # 只有日期变了不算变化
    echo "$(date -Is) 快照 $D 无变化（$count 条）"; pushed=same; break
  fi
  cp "$WORK/说明.txt" "$WT/$SUBDIR/导出说明.txt"; git -C "$WT" add "$SUBDIR/导出说明.txt"
  git -C "$WT" -c user.name=kb-trial -c user.email=kb-trial@localhost commit -q -m "试用机知识快照 $D"
  if git -C "$WT" push -q origin "HEAD:${up#*/}" 2>/dev/null; then pushed=yes; break; fi
done
[ -n "$pushed" ] || fail push "推送资料仓 3 次都失败"

be python -m app.cli kb-snapshot-record --state ok --count "$count" >/dev/null || echo "成功审计没记上" >&2
[ "$pushed" = yes ] && echo "$(date -Is) 已推送快照 $D：$count 条"
exit 0
