#!/usr/bin/env bash
# 六期 G10：测试机每晚对 main 做一次整体回归（docs/测试交接规范.md 第 5 节）。
# 做完：拉 origin/main → 独立 compose 项目、新库起整套 → scripts/smoke_test.sh → 浏览器端到端冒烟（frontend/e2e）
#       → 黄金项目端到端回归（tests/test_golden_chain_a82.py，经 scripts/pytest_iso.sh 在容器里跑）→ compose down -v 清理。
# 输出全部落日志目录，终端只打印一行结论：
#   每晚回归 <日期> 通过|不通过（失败项）|环境问题未测（原因）；main <上次>..<本次>（N 个提交）；日志 <目录>
# 用法：bash scripts/nightly_main_regression.sh
# 配置（环境变量，本机适配用配置项，不改脚本）：
#   NIGHTLY_REPO        专用于每晚回归的仓库目录（默认 $HOME/cp-nightly；只拉 main，不在里面改文件）
#   NIGHTLY_LOG_ROOT    日志根目录（默认 $HOME/nightly-logs；每晚一个子目录，锁文件和上次提交也在这里）
#   NIGHTLY_ENV_FILE    .env 来源（默认 $NIGHTLY_REPO/.env；需含 TEST_ACCOUNT_*，按 .env.example 注释配置）
#   NIGHTLY_WEB_PORT / NIGHTLY_TLS_PORT / NIGHTLY_BACKEND_PORT   端口（默认 8580 / 8582 / 8581，避开环境 A～D）
#   NIGHTLY_HEALTH_TIMEOUT  等待整套健康的秒数（默认 450）
#   NIGHTLY_WORKER_TIMEOUT  整套健康后再等 worker 心跳就绪的秒数（默认 120，#1031）
#   COMPOSE_PROFILES    compose 原生配置；含 mock-llm 时脚本把 .env 的模型地址强制改为模拟模型（#1031）
# 退出码：0 通过，1 不通过，3 环境问题未测，4 上一轮还在跑（本轮跳过）。
set -u
REPO="${NIGHTLY_REPO:-$HOME/cp-nightly}"
LOG_ROOT="${NIGHTLY_LOG_ROOT:-$HOME/nightly-logs}"
DAY="$(date +%Y-%m-%d)"
mkdir -p "$LOG_ROOT" || { echo "每晚回归 $DAY 环境问题未测（建不了日志目录 $LOG_ROOT）"; exit 3; }
LOGDIR="$LOG_ROOT/$(date +%Y%m%d-%H%M%S)"
mkdir -p "$LOGDIR"
RUNLOG="$LOGDIR/run.log"
export COMPOSE_PROJECT_NAME="cpnightly"
export WEB_PORT="${NIGHTLY_WEB_PORT:-8580}" WEB_TLS_PORT="${NIGHTLY_TLS_PORT:-8582}" BACKEND_DEBUG_PORT="${NIGHTLY_BACKEND_PORT:-8581}"
BASE="http://localhost:$WEB_PORT"
RANGE="?"
FAILS=()
UP=0

log() { echo "[$(date +%T)] $*" >> "$RUNLOG"; }
finish() {  # finish <退出码> <结论>
  if [ "$UP" = 1 ]; then
    docker compose logs --no-color > "$LOGDIR/compose.log" 2>&1
    docker compose down -v --remove-orphans >> "$LOGDIR/down.log" 2>&1
  fi
  [ -f "$REPO/.env.real" ] && mv -f "$REPO/.env.real" "$REPO/.env"   # 还原 mock_llm_env 改之前的 .env
  echo "每晚回归 $DAY $2；main $RANGE；日志 $LOGDIR"
  exit "$1"
}
env_fail() { log "环境问题：$1"; finish 3 "环境问题未测（$1）"; }

# 锁文件防重复：同一时刻只跑一份
exec 9> "$LOG_ROOT/nightly.lock"
if ! flock -n 9; then
  echo "每晚回归 $DAY 跳过：上一轮还在跑（锁 $LOG_ROOT/nightly.lock）"
  exit 4
fi

for c in git docker curl flock; do command -v "$c" > /dev/null || env_fail "缺 $c"; done
docker info > /dev/null 2>&1 || env_fail "docker 不可用"
[ -d "$REPO/.git" ] || env_fail "仓库目录 $REPO 不存在（git clone 一份专用于每晚回归）"
cd "$REPO" || env_fail "进不了 $REPO"
ENV_FILE="${NIGHTLY_ENV_FILE:-$REPO/.env}"
[ -f "$ENV_FILE" ] || env_fail ".env 不存在：$ENV_FILE"
[ "$ENV_FILE" = "$REPO/.env" ] || cp "$ENV_FILE" "$REPO/.env"
# >>> mock_llm_env
# mock_llm_env <.env 路径>（#1031）：COMPOSE_PROFILES 含 mock-llm 时，模型地址强制指向模拟模型，
# 清掉真实模型的密钥、目录和外部模型开关，不读 .env 里的真实模型配置；不含 mock-llm 时不动。
# 原文件先留一份 <.env>.real（同目录，不进日志），收尾时 finish 还原。
mock_llm_env() {
  case ",${COMPOSE_PROFILES:-}," in *,mock-llm,*) ;; *) return 0 ;; esac
  local f="$1" k v
  [ -f "$f.real" ] || cp -p "$f" "$f.real"
  for kv in "LLM_BASE_URL=http://mock-llm:8000/v1" "LLM_API_KEY=" "LLM_MODEL_CATALOG=" "LLM_EXTERNAL=false"; do
    k="${kv%%=*}"; v="${kv#*=}"
    sed -i "/^$k=/d" "$f"
    printf '%s=%s\n' "$k" "$v" >> "$f"
  done
}
# <<< mock_llm_env
mock_llm_env "$REPO/.env"

# 1. 拉 origin/main（仓库只用来跑回归，有未提交改动视为环境问题）
[ -z "$(git status --porcelain --untracked-files=no)" ] || env_fail "$REPO 有未提交改动"
git fetch origin > "$LOGDIR/git.log" 2>&1 || env_fail "git fetch 失败"
git checkout --detach origin/main >> "$LOGDIR/git.log" 2>&1 || env_fail "检出 origin/main 失败"
NOW="$(git rev-parse --short HEAD)"
PREV="$(cat "$LOG_ROOT/last_main" 2>/dev/null || true)"
if [ -n "$PREV" ] && git cat-file -e "$PREV^{commit}" 2>/dev/null; then
  RANGE="$PREV..$NOW（$(git rev-list --count "$PREV..HEAD") 个提交）"
else
  RANGE="$NOW（首次）"
fi
log "main $RANGE"

# 2. 独立 compose 项目、新库起整套（先清掉上一轮可能残留的本项目）
docker compose down -v --remove-orphans > "$LOGDIR/down.log" 2>&1
UP=1
docker compose up -d --build > "$LOGDIR/up.log" 2>&1 || env_fail "docker compose up --build 失败（up.log）"
# 复用 pr_test.sh 的健康等待（#787）
# shellcheck disable=SC1090
source <(sed -n '/^# >>> wait_healthy/,/^# <<< wait_healthy/p' scripts/pr_test.sh)
wait_healthy "$BASE" "${NIGHTLY_HEALTH_TIMEOUT:-450}" "$LOGDIR" || env_fail "服务未全部健康（health.log、failed.txt）"
wait_worker "$BASE" "${NIGHTLY_WORKER_TIMEOUT:-120}" "$LOGDIR" || env_fail "worker 心跳未就绪（worker.log）"
log "整套健康：项目 $COMPOSE_PROJECT_NAME，端口 $WEB_PORT"

# 3. 冒烟
bash scripts/smoke_test.sh "$BASE" > "$LOGDIR/smoke.log" 2>&1
case $? in
  0) log "冒烟通过" ;;
  2) env_fail "冒烟连不上 $BASE" ;;
  *) FAILS+=("冒烟"); log "冒烟不通过（smoke.log）" ;;
esac

# 4. 浏览器端到端冒烟（与 CI 同一套：登录 → 我的项目 → BANK-A 驾驶舱，无 console error）
env_val() { grep -E "^$1=" .env | tail -1 | cut -d= -f2-; }
if command -v npx > /dev/null; then
  if (cd frontend && npm ci > "$LOGDIR/e2e_npm.log" 2>&1); then
    sleep $(( 31 - $(date +%s) % 30 ))   # 冒烟刚用过当前窗口的动态码，换新窗口防重放；npm ci 之后再取码，免得过期
    TOTP="$(docker compose exec -T backend python -c 'import pyotp, sys; print(pyotp.TOTP(sys.argv[1]).now())' "$(env_val TEST_ACCOUNT_TOTP_SECRET)" 2>> "$LOGDIR/e2e.log")"
    if (cd frontend && E2E_BASE_URL="$BASE" E2E_USER="$(env_val TEST_ACCOUNT_USERNAME)" E2E_PASS="$(env_val TEST_ACCOUNT_PASSWORD)" E2E_TOTP="$TOTP"         npx playwright test --output "$LOGDIR/e2e-results" >> "$LOGDIR/e2e.log" 2>&1); then
      log "浏览器端到端冒烟通过"
    else
      FAILS+=("浏览器端到端"); log "浏览器端到端不通过（e2e.log，失败截图与 trace 在 e2e-results）"
    fi
  else
    FAILS+=("浏览器端到端（npm ci 失败，环境问题未测）"); log "npm ci 失败（e2e_npm.log）"
  fi
else
  FAILS+=("浏览器端到端（缺 node，环境问题未测）"); log "缺 npx，浏览器端到端未测"
fi

# 5. 黄金项目端到端回归（容器里跑 pytest，四期 G7）
if bash scripts/pytest_iso.sh --repo "$REPO" --tag nightly-golden -- -q tests/test_golden_chain_a82.py > "$LOGDIR/golden.log" 2>&1; then
  log "黄金项目端到端回归通过"
else
  FAILS+=("黄金项目端到端"); log "黄金项目端到端不通过（golden.log）"
fi

# 6. 结论
echo "$NOW" > "$LOG_ROOT/last_main"
if [ "${#FAILS[@]}" = 0 ]; then
  finish 0 "通过"
fi
WHAT="$(printf '%s、' "${FAILS[@]}")"; WHAT="${WHAT%、}"
finish 1 "不通过（$WHAT）"
