#!/usr/bin/env bash
# 六期 G9：旧库升级迁移检查（CI，pull_request 时跑）。
# 补空库冒烟测不出的“迁移碰到已有数据”：
#   1. 用 PR 的 base 提交起整套（迁移到 base 的最新版本），灌虚拟种子数据：
#      启动时 SEED_DEMO_DATA 演示数据（BANK-A、GRID-B 等）+ kb-import knowledge/samples --submit + base 版冒烟（对话、运行等）
#   2. 停服务、保留数据卷，切到 PR 版本：先单独跑 python -m app.core.migrate（主链 alembic、知识区链 alembic_kb 升到 head，分库）
#   3. PR 新增了迁移的链：降回 base 的版本再升回 head（两条链分别做；没有新增就跳过；UPG_FORCE_ROUNDTRIP=1 时强制降一级再升回，验证脚本用）
#   4. 已有数据没丢（项目、知识条目、用户行数与升级前一致）、审计链校验通过、库版本等于代码链头
#   5. PR 版本起整套，跑现有冒烟 scripts/smoke_test.sh
# 用法（仓库根目录，已 bash scripts/ci_env.sh 生成 .env）：bash scripts/ci_upgrade_check.sh <base 提交> [日志目录]
# 大输出只落日志目录，终端每步一行；失败时打印相关日志末尾。结束 down -v 并删 base 工作树。
set -euo pipefail
BASE_SHA="${1:?用法：ci_upgrade_check.sh <base 提交> [日志目录]}"
LOGDIR="${2:-/tmp/upgrade-check}"
ROOT="$(pwd)"
BASE_DIR="$(mktemp -d)/base"
WEB="http://localhost:8080"
export COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME:-cpupg}"   # base 与 PR 用同一个项目名 = 同一组数据卷
mkdir -p "$LOGDIR"
LOGDIR="$(cd "$LOGDIR" && pwd)"

dc() { docker compose --profile mock-llm "$@"; }
step() { echo "[$(date +%T)] $*"; }
fail() { echo "不通过：$1"; [ -n "${2:-}" ] && tail -40 "$LOGDIR/$2"; exit 1; }
cleanup() {
  (cd "$ROOT" && dc logs --no-color > "$LOGDIR/compose.log" 2>&1 || true)
  (cd "$ROOT" && dc down -v > /dev/null 2>&1 || true)
  git -C "$ROOT" worktree remove --force "$BASE_DIR" > /dev/null 2>&1 || true
}
trap cleanup EXIT
wait_health() {  # wait_health <日志名>
  for _ in $(seq 1 90); do
    curl -sf --max-time 5 "$WEB/api/health" > /dev/null && return 0
    sleep 5
  done
  dc logs --no-color --tail 80 backend > "$LOGDIR/$1" 2>&1 || true
  return 1
}
psql_q() {  # psql_q <库> <SQL>
  dc exec -T postgres psql -U consult -d "$1" -tAc "$2" | tr -d '[:space:]'
}
counts() {
  echo "projects=$(psql_q consult 'select count(*) from projects')" \
       "users=$(psql_q consult 'select count(*) from users')" \
       "kb_items=$(psql_q consult_kb 'select count(*) from kb_items')"
}
in_backend() {  # 在 PR 版后端镜像里跑一次性命令（不起服务）
  dc run --rm --no-deps -T backend "$@"
}
env_val() { grep -E "^$1=" "$ROOT/.env" | tail -1 | cut -d= -f2-; }
USER_NAME="$(env_val TEST_ACCOUNT_USERNAME)"

# ---- 1. base 版本起整套、灌数据
step "base $(git rev-parse --short "$BASE_SHA")：检出并起整套"
git worktree add --detach "$BASE_DIR" "$BASE_SHA" > "$LOGDIR/worktree.log" 2>&1 || fail "检出 base 失败" worktree.log
cp "$ROOT/.env" "$BASE_DIR/.env"
cd "$BASE_DIR"
dc up -d --build > "$LOGDIR/base_up.log" 2>&1 || fail "base 版本 compose up 失败" base_up.log
wait_health base_health.log || fail "base 版本服务未就绪" base_health.log
dc exec -T backend python -m app.cli grant-role --username "$USER_NAME" --role knowledge_expert > "$LOGDIR/base_seed.log" 2>&1 \
  || fail "base 版本授予知识专家角色失败" base_seed.log
# 样例里有引用依据原文的条目，库里没有原文时这几条会被拒（退出码非 0）；其余条目入库即可，下面核对知识条目数 > 0
dc exec -T backend python -m app.cli kb-import /srv/knowledge/samples --as "$USER_NAME" --submit >> "$LOGDIR/base_seed.log" 2>&1 || true
[ "$(psql_q consult_kb 'select count(*) from kb_items')" -gt 0 ] || fail "base 版本知识样例一条也没导入" base_seed.log
dc exec -T backend python -m app.cli revoke-role --username "$USER_NAME" --role knowledge_expert >> "$LOGDIR/base_seed.log" 2>&1 \
  || fail "base 版本撤销知识专家角色失败" base_seed.log
# base 冒烟只为多造数据（对话、运行记录），不通过只告警：main 自己的冒烟由 compose job 把关
if SMOKE_EXPECT_LLM=ok bash scripts/smoke_test.sh "$WEB" > "$LOGDIR/base_smoke.log" 2>&1; then
  step "base 冒烟通过（造数据）"
else
  step "警告：base 冒烟未全部通过，只影响造数据量（base_smoke.log）"
fi
BASE_MAIN="$(psql_q consult 'select version_num from alembic_version')"
BASE_KB="$(psql_q consult_kb 'select version_num from alembic_version_kb')"
BEFORE="$(counts)"
step "base 库版本 主链=$BASE_MAIN 知识区=$BASE_KB；数据 $BEFORE"
[ -n "$BASE_MAIN" ] && [ -n "$BASE_KB" ] || fail "读不到 base 库版本"
dc stop > /dev/null 2>&1
cd "$ROOT"

# ---- 2. 切到 PR 版本：单独升级两条链
step "PR $(git rev-parse --short HEAD)：构建并升级迁移"
dc build > "$LOGDIR/pr_build.log" 2>&1 || fail "PR 版本镜像构建失败" pr_build.log
dc up -d --wait postgres redis minio > "$LOGDIR/pr_deps.log" 2>&1 || fail "PR 版本数据库未就绪" pr_deps.log
in_backend python -m app.core.migrate > "$LOGDIR/migrate.log" 2>&1 || fail "已有数据上升级迁移失败" migrate.log
HEADS="$(in_backend python -c '
from alembic.script import ScriptDirectory
from app.core.migrate import alembic_config
print(*(ScriptDirectory.from_config(alembic_config(chain=c)).get_heads()[0] for c in ("main", "kb")))' 2> "$LOGDIR/heads.log")" \
  || fail "读不到代码链头" heads.log
read -r HEAD_MAIN HEAD_KB <<< "$HEADS"
step "升级完成：主链 $BASE_MAIN -> $HEAD_MAIN，知识区 $BASE_KB -> $HEAD_KB"

# ---- 3. 新增迁移：降回 base 版本再升回（两条链分别做）
roundtrip() {  # roundtrip <链名> <alembic 前缀参数> <base 版本> <头>
  local name="$1" opt="$2" base="$3" head="$4" target
  if [ "$base" != "$head" ]; then target="$base"
  elif [ "${UPG_FORCE_ROUNDTRIP:-0}" = 1 ]; then target="-1"
  else step "$name：PR 没有新增迁移，跳过降级往返"; return 0; fi
  # shellcheck disable=SC2086
  in_backend sh -c "alembic $opt downgrade $target && alembic $opt upgrade head" > "$LOGDIR/roundtrip_$name.log" 2>&1 \
    || fail "$name 降级到 $target 再升回失败（已有数据上）" "roundtrip_$name.log"
  step "$name：降级到 $target 再升回 head 通过"
}
roundtrip 主链 "" "$BASE_MAIN" "$HEAD_MAIN"
roundtrip 知识区链 "-n kb" "$BASE_KB" "$HEAD_KB"

# ---- 4. 已有数据、审计链、库版本
AFTER="$(counts)"
[ "$AFTER" = "$BEFORE" ] || fail "升级后数据行数变了：升级前 $BEFORE，升级后 $AFTER"
NOW_MAIN="$(psql_q consult 'select version_num from alembic_version')"
NOW_KB="$(psql_q consult_kb 'select version_num from alembic_version_kb')"
[ "$NOW_MAIN $NOW_KB" = "$HEAD_MAIN $HEAD_KB" ] || fail "库版本 $NOW_MAIN $NOW_KB 不等于代码链头 $HEAD_MAIN $HEAD_KB"
in_backend python -m app.cli verify-audit > "$LOGDIR/verify_audit.log" 2>&1 || fail "升级后审计链校验未通过" verify_audit.log
step "已有数据保留（$AFTER），库版本等于链头，审计链校验通过"

# ---- 5. PR 版本起整套，跑现有冒烟
dc up -d > "$LOGDIR/pr_up.log" 2>&1 || fail "PR 版本 compose up 失败" pr_up.log
wait_health pr_health.log || fail "PR 版本在旧库上服务未就绪" pr_health.log
SMOKE_EXPECT_LLM=ok bash scripts/smoke_test.sh "$WEB" > "$LOGDIR/pr_smoke.log" 2>&1 || fail "旧库升级后冒烟未通过" pr_smoke.log
step "旧库升级后冒烟：$(grep -E '通过|失败' "$LOGDIR/pr_smoke.log" | tail -1)"
echo "通过：旧库升级迁移检查（主链 $BASE_MAIN -> $HEAD_MAIN，知识区 $BASE_KB -> $HEAD_KB）"
