#!/usr/bin/env bash
# 四期 B25：试用机 / 部署机上的采集闭环定时同步（平台侧）。平台从不访问采集机，只经私有资料仓 Consult_Knowledge 交换。
#   1) 拉资料仓；2) kb-acquire-dispatch 出本周下发包，有任务就写 dispatch/<日期>-<主机>.json 提交推送（采集机每小时取）；
#   3) 资料仓 sources/returns/ 下新出现的回传批次（含 manifest.json）逐个 kb-acquire-import --auto-manifest 入库；
#   4) 资料仓 question_bank/*.yaml 有变化就 survey-import 导入调研题库（按题号增改，内容不变不重跑）；
#   5) #978：KB_IMPORT_DIRS 列的条目目录内容有变化就 kb-import --submit 自动导入（结果在“入库批次”页看，失败可重跑）。
#   6) #1556：资料仓 sources/变化监测记录.csv（采集机每天 watch.py 写）近 7 天的“有变化”进缺口池直接采集、
#        “取不到”转需人工下载，在出下发包之前跑，当轮就下发；可反复跑，已登记的不重复。
# 配置（环境变量或 scripts/kb_acquire_sync.env）：
#   COMPOSE_DIR   平台 compose 目录（默认本仓库根）
#   KB_REPO       资料仓在宿主机的路径（须就是 .env 里 KB_DOWNLOADS_DIR，或其上级 / 下级按 KB_CONTAINER_ROOT 对应）
#   KB_CONTAINER_ROOT  KB_REPO 在后端容器里的路径（默认 /srv/knowledge/downloads）
#   KB_IMPORT_AS  入库发起人（知识管理员账号，必填）
#   KB_SYNC_STATE 已导入批次记录（默认 $HOME/.kb_acquire_sync.done；题库指纹记在同名 .qbank 文件）
#   KB_SYNC_HOST  下发包文件名里的主机标识（默认 hostname -s）
#   KB_IMPORT_DIRS  资料仓里要自动导入的条目目录（相对 KB_REPO，空格分隔；默认空 = 不自动导入），指纹记在 $STATE.items
#   KB_SYNC_STALL_DIR  #1856：资料仓分叉 / 工作区有改动时另存本地提交和改动的目录（默认 $HOME/kb_acquire_sync.stall）
# #1856：资料仓在部署机上只读只拉取（scripts/kb_repo_sync.sh）：拉取失败记审计 kb.sync.fail 并告警；本地领先或工作区脏时
#   另存 bundle 再对齐到上游、记 kb.sync.realign 并告警，同步照常继续；下发包不在工作区提交，直接在上游最新提交上生成推送。
#   状态文件 $STATE.repo 一行：时间 状态 领先 落后 HEAD 上游（只有哈希和数量）。
# 建议 cron：17 * * * * bash <仓库>/scripts/kb_acquire_sync.sh >> $HOME/kb_acquire_sync.log 2>&1
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
[ -f "$ROOT/scripts/kb_acquire_sync.env" ] && . "$ROOT/scripts/kb_acquire_sync.env"
COMPOSE_DIR="${COMPOSE_DIR:-$ROOT}"
KB_REPO="${KB_REPO:?要设 KB_REPO（资料仓路径）}"
KB_CONTAINER_ROOT="${KB_CONTAINER_ROOT:-/srv/knowledge/downloads}"
KB_IMPORT_AS="${KB_IMPORT_AS:?要设 KB_IMPORT_AS（知识管理员账号）}"
STATE="${KB_SYNC_STATE:-$HOME/.kb_acquire_sync.done}"
HOST="${KB_SYNC_HOST:-$(hostname -s)}"
LOCK="${KB_SYNC_LOCK:-/tmp/kb_acquire_sync.lock}"
exec 9>"$LOCK"
flock -n 9 || { echo "$(date -Is) 上一轮还在跑，跳过"; exit 0; }
touch "$STATE"
cli() { (cd "$COMPOSE_DIR" && docker compose exec -T backend python -m app.cli "$@"); }
. "$ROOT/scripts/kb_repo_sync.sh"
kb_sync_record() { cli kb-sync-record "$@" || echo "资料仓同步状态记录失败（告警可能漏发），看本日志"; }
KB_SYNC_REPO_STATE="$STATE.repo"
echo "$(date -Is) 同步开始"
kb_repo_align "$KB_REPO" "${KB_SYNC_STALL_DIR:-$HOME/kb_acquire_sync.stall}" || exit 1

# 变化监测：有变化 → 直接采集缺口（本轮下发），取不到 → 需人工下载；失败不影响后面各步
if [ -f "$KB_REPO/sources/变化监测记录.csv" ]; then
  cli kb-watch-feed "$KB_CONTAINER_ROOT/sources/变化监测记录.csv" || echo "变化监测记录导入失败，下轮重试"
fi

# 下发：同一天同主机只写一份；内容与已有同名文件相同则不提交
cli kb-acquire-dispatch --out /tmp/kb_dispatch.json
PKG="$(cd "$COMPOSE_DIR" && docker compose exec -T backend cat /tmp/kb_dispatch.json)"
N="$(printf '%s' "$PKG" | python3 -c 'import json,sys; print(len(json.load(sys.stdin).get("tasks", [])))')"
if [ "$N" -gt 0 ]; then
  # #1856：包在资料仓之外生成，直接在上游最新提交上提交推送，不在资料仓工作区留文件或未推送的提交
  F="dispatch/$(date +%Y%m%d)-$HOST.json"
  TMP_PKG="$(mktemp)"
  printf '%s\n' "$PKG" > "$TMP_PKG"
  if kb_repo_publish "$KB_REPO" "$F" "$TMP_PKG" "B25 下发包：$N 个任务（$HOST）"; then
    echo "下发包 $N 个任务"
  else
    _kb_repo_fail push || true
    echo "下发包推送失败，下轮重出（同周同网址沿用原包号）"
  fi
  rm -f "$TMP_PKG"
else
  echo "本周无直接采集任务"
fi

# 回传：新批次逐个导入；失败的不记已完成，下轮重试并在日志里留原因
shopt -s nullglob
for m in "$KB_REPO"/sources/returns/*/manifest.json; do
  id="$(basename "$(dirname "$m")")"
  grep -qxF "$id" "$STATE" && continue
  if cli kb-acquire-import "$KB_CONTAINER_ROOT/sources/returns/$id" --auto-manifest --as "$KB_IMPORT_AS"; then
    echo "$id" >> "$STATE"
    echo "回传批次 $id 已导入"
  else
    echo "回传批次 $id 导入失败，下轮重试"
  fi
done
# 调研题库：题库文件指纹变了才导入；导入失败不记指纹，下轮重试
QB=("$KB_REPO"/question_bank/*.yaml)
if [ "${#QB[@]}" -gt 0 ]; then
  SUM="$(cat "${QB[@]}" | sha256sum | cut -d' ' -f1)"
  if [ "$SUM" != "$(cat "$STATE.qbank" 2>/dev/null || true)" ]; then
    if cli survey-import "${QB[@]/#$KB_REPO/$KB_CONTAINER_ROOT}"; then
      echo "$SUM" > "$STATE.qbank"
    else
      echo "调研题库导入失败，下轮重试"
    fi
  fi
fi
# 条目目录：目录在资料仓里的树哈希变了才导入（重导入同一内容为“无变化”，指纹只为省一次调用）；失败不记指纹，下轮重试
for d in ${KB_IMPORT_DIRS:-}; do
  [ -d "$KB_REPO/$d" ] || { echo "条目目录 $d 不存在，跳过"; continue; }
  TREE="$(git -C "$KB_REPO" rev-parse "HEAD:$d" 2>/dev/null || true)"
  grep -qxF "$d $TREE" "$STATE.items" 2>/dev/null && continue
  if cli kb-import "$KB_CONTAINER_ROOT/$d" --submit --as "$KB_IMPORT_AS"; then
    { grep -v "^$d " "$STATE.items" 2>/dev/null || true; echo "$d $TREE"; } > "$STATE.items.tmp" && mv "$STATE.items.tmp" "$STATE.items"
    echo "条目目录 $d 已导入"
  else
    echo "条目目录 $d 导入失败，下轮重试"
  fi
done
echo "$(date -Is) 同步结束"
