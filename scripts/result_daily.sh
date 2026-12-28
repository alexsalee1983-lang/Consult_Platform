#!/usr/bin/env bash
# #2350 M2/M3：按结果结单每日脚本（部署机：测试机环境 K 或试用机，北京时间 09:30 后跑一次，日报 09:00 记）。
#   30 9 * * * bash $HOME/<平台目录>/scripts/result_daily.sh >> $HOME/cp-logs/result_daily.log 2>&1
# 流程：后端容器 kb-flow --daily 3 --json 取最近 3 份日报（审计 kb.flow_daily）→ result_close.py fetch 加首行
#   RESULT host=<K|trial> head=<本机仓库提交> at=<UTC 时间> 键=值 → 落 $RESULT_OUT_DIR/kb_flow_<日期>.txt
#   → result_close.py daily：补标签、单上“达标：”行连续达标才关单（关单评论首行即 RESULT 行）、人手关掉的重开。
# 环境变量：RESULT_HOST（K 或 trial，默认 K）、RESULT_DC（compose 命令，默认 docker compose）、RESULT_OUT_DIR（默认 $HOME/cp-logs/result）、
#   RESULT_DRY_RUN=1 只列不动。gh 要已登录（只用 issue 读写）。同一时刻只跑一份（锁文件）。
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
HOST="${RESULT_HOST:-K}"
OUT_DIR="${RESULT_OUT_DIR:-$HOME/cp-logs/result}"
read -r -a DC <<< "${RESULT_DC:-docker compose}"
mkdir -p "$OUT_DIR"
exec 9>"$OUT_DIR/.result_daily.lock"
flock -n 9 || { echo "上一份 result_daily 还在跑，跳过"; exit 0; }
out="$OUT_DIR/kb_flow_$(date +%Y%m%d).txt"
"${DC[@]}" exec -T backend python -m app.cli kb-flow --daily 3 --json \
  | python3 scripts/result_close.py fetch --host "$HOST" --head "$(git rev-parse --short HEAD)" > "$out"
head -1 "$out"
dry=()
[ "${RESULT_DRY_RUN:-0}" = 1 ] && dry=(--dry-run)
python3 scripts/result_close.py daily --reports "$out" "${dry[@]}"
