#!/usr/bin/env bash
# 回归评测门依据查询集对照（#1212）。只读：不改 .env、不改配置与知识数据，只跑 kb-eval 检索评测和读评测门摘要。
# 在部署机（试用机）compose 目录（仓库根目录）执行：
#   bash scripts/gate_evalset_check.sh <评测账号> [输出目录，默认 /tmp/gate1212]
# 对比两份题集的依据查询准确率：
#   A = 代码仓平台样例 knowledge/eval/samples.yaml（REGRESSION_GATE_KB 留空时评测门用的，期望编号是示范条目）
#   B = 资料仓正式题 /srv/knowledge/downloads/eval/formal.yaml（本单建议部署机设的 REGRESSION_GATE_KB）
# 预期：A 约 20%～25%（示范编号正式库查不到），B 明显高于 A；B 也低时把输出目录发回 #1212 转线 3 查检索。
# 最后打印最近一次评测门摘要（eval-gate-summary，只有题号与命中类别）。输出只有指标、题号与类别，不含原文。
set -u
AS="${1:?用法：bash scripts/gate_evalset_check.sh <评测账号> [输出目录]}"
OUT="${2:-/tmp/gate1212}"
mkdir -p "$OUT"
run() {  # $1 名称 $2 容器内题集路径
  echo "== $1：$2"
  if ! docker compose exec -T backend test -f "$2"; then echo "题集不存在：$2"; return; fi
  docker compose exec -T backend python -m app.cli kb-eval "$2" --as "$AS" --out "/tmp/gate1212_$1.json" >"$OUT/$1.txt" 2>&1
  echo "退出码 $?（0 = 准确率 ≥ 90%）"
  # /tmp 是内存盘（#1391），docker cp 读不到，用 exec cat 取
  docker compose exec -T backend cat "/tmp/gate1212_$1.json" >"$OUT/$1.json" 2>/dev/null || true
  tail -15 "$OUT/$1.txt"
}
run samples /srv/knowledge/eval/samples.yaml
run formal /srv/knowledge/downloads/eval/formal.yaml
echo "== 最近一次评测门摘要"
docker compose exec -T backend python -m app.cli eval-gate-summary 2>&1 | tail -30
echo "明细在 $OUT（samples.txt/json、formal.txt/json）"
