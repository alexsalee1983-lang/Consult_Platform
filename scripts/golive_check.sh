#!/usr/bin/env bash
# 上线前检查清单自检（部署手册第七节，#1125）。只读：不改任何配置、数据，不写审计。
# 在部署机 compose 目录（仓库根目录）执行：
#   bash scripts/golive_check.sh                     # 生产口径
#   bash scripts/golive_check.sh --mode trial        # 试用环境（虚拟数据）：APP_ENV 非 prod、测试账号标“试用放行”
#   bash scripts/golive_check.sh --check-env <文件> [--mode trial]   # 只判 .env（不碰 docker，单测用）
#   bash scripts/golive_check.sh --check-promises [--repo-root <目录>]  # 只判“承诺兑现”（告知承诺 → 测试名，#1948）
# 可选：--env-file <文件>（默认 .env）、--backup-dir <备份根目录>（默认 $BACKUP_DIR 或 /srv/backups/consult-platform）
# 输出“编号 判定 说明”表；判定为 通过 / 不通过 / 试用放行 / 需人工。退出码 = 不通过项数。
# 只打印键名与判定，不打印任何密钥值或 .env 内容。
set -u
MODE=prod
ENV_FILE=.env
ONLY_ENV=0
ONLY_PROMISES=0
REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BACKUP_ROOT="${BACKUP_DIR:-/srv/backups/consult-platform}"

need_arg() {  # need_arg <剩余参数个数> <选项名>：选项缺值时报错退出，避免 shift 2 失败死循环
  if [ "$1" -lt 2 ]; then echo "缺少参数：$2" >&2; exit 64; fi
}
while [ $# -gt 0 ]; do
  case "$1" in
    --mode|--env-file|--check-env|--backup-dir|--repo-root) need_arg "$#" "$1" ;;
  esac
  case "$1" in
    --mode) MODE="${2:-}"; shift 2 ;;
    --env-file) ENV_FILE="${2:-}"; shift 2 ;;
    --check-env) ONLY_ENV=1; ENV_FILE="${2:-}"; shift 2 ;;
    --backup-dir) BACKUP_ROOT="${2:-}"; shift 2 ;;
    --check-promises) ONLY_PROMISES=1; shift ;;
    --repo-root) REPO_ROOT="${2:-}"; shift 2 ;;
    -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
    *) echo "未知参数：$1" >&2; exit 64 ;;
  esac
done
case "$MODE" in prod|trial) ;; *) echo "--mode 只能是 prod 或 trial" >&2; exit 64 ;; esac

FAIL=0
row() {  # row <编号> <判定> <说明>
  printf '%-6s %-8s %s\n' "$1" "$2" "$3"
  if [ "$2" = "不通过" ]; then FAIL=$((FAIL + 1)); fi
}
relax() {  # 试用模式放行，否则不通过
  if [ "$MODE" = trial ]; then echo "试用放行"; else echo "不通过"; fi
}

# 取 .env 里某个开关键的值（最后一次赋值；去引号、行尾注释、空白，转小写）。只用于非密钥开关。
env_flag() {
  grep -E "^[[:space:]]*(export[[:space:]]+)?$1=" "$ENV_FILE" 2>/dev/null | tail -n1 | cut -d= -f2- \
    | sed -e 's/[[:space:]]#.*$//' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e "s/^[\"']//" -e "s/[\"']\$//" \
    | tr -d '\r' | tr '[:upper:]' '[:lower:]'
}
# 列出已生效（未注释）的、以某前缀开头的键名，空格分隔；只输出键名
env_keys() {
  grep -oE "^[[:space:]]*(export[[:space:]]+)?$1[A-Z0-9_]*=" "$ENV_FILE" 2>/dev/null \
    | sed -e 's/^[[:space:]]*//' -e 's/^export[[:space:]]*//' -e 's/=$//' | sort -u | tr '\n' ' ' | sed 's/ $//'
}

check_env() {
  if [ ! -f "$ENV_FILE" ]; then
    row "5" "不通过" "找不到 $ENV_FILE"
    return
  fi
  local v keys perm
  v="$(env_flag APP_ENV)"
  if [ "$v" = prod ]; then row "1a" "通过" "APP_ENV=prod"
  else row "1a" "$(relax)" "APP_ENV 不是 prod（当前 ${v:-未设置}）"; fi

  v="$(env_flag LLM_EXTERNAL)"
  if [ "$v" = true ] || [ "$v" = 1 ] || [ "$v" = yes ]; then row "llm" "不通过" "LLM_EXTERNAL 为 true（只允许开发测试环境用外部模型）"
  else row "llm" "通过" "LLM_EXTERNAL 不为 true"; fi

  v="$(env_flag COOKIE_SECURE)"
  if [ "$v" = true ] || [ "$v" = 1 ] || [ "$v" = yes ]; then row "cookie" "通过" "COOKIE_SECURE=true"
  else row "cookie" "不通过" "COOKIE_SECURE 不是 true"; fi

  keys="$(echo $(env_keys TEST_ACCOUNT_) $(env_keys TEST_KB_ADMIN_) $(env_keys TEST_LEAD_) $(env_keys TEST_LEAD2_))"
  if [ -z "$keys" ]; then row "5a" "通过" "无 TEST_ACCOUNT_*、TEST_KB_ADMIN_*、TEST_LEAD_*、TEST_LEAD2_*"
  else row "5a" "$(relax)" "存在测试账号键：$keys"; fi

  keys="$(env_keys BOOTSTRAP_ADMIN_)"
  if [ -z "$keys" ]; then row "5b" "通过" "无 BOOTSTRAP_ADMIN_*"
  else row "5b" "不通过" "首个管理员建好后应删除：$keys"; fi

  # 回归评测关口（负责人 2026-12-10）：换模型/改检索参数先评测，退化自动回退
  v="$(env_flag REGRESSION_GATE)"
  if [ "$v" = true ] || [ "$v" = 1 ] || [ "$v" = yes ]; then
    if [ -n "$(env_flag REGRESSION_GATE_AS)" ]; then row "14" "通过" "REGRESSION_GATE=true，评测账号已配置"
    else row "14" "不通过" "REGRESSION_GATE_AS 未配置（跑评测的账号，需知识读权限）"; fi
  else row "14" "$(relax)" "REGRESSION_GATE 未打开（换模型前不会先跑回归评测）"; fi

  perm="$(stat -c %a "$ENV_FILE" 2>/dev/null || stat -f %Lp "$ENV_FILE" 2>/dev/null || true)"
  if [ "$perm" = 600 ] || [ "$perm" = 400 ]; then row "5c" "通过" "$ENV_FILE 权限 $perm"
  elif [ -z "$perm" ]; then row "5c" "需人工" "读不到权限，ls -l $ENV_FILE 确认为 600"
  else row "5c" "不通过" "$ENV_FILE 权限 $perm，应为 600（chmod 600 $ENV_FILE）"; fi
}

check_runtime() {
  local out bad line v
  # 1 容器状态
  if ! out="$(docker compose ps --format '{{.Service}} {{.State}} {{.Health}}' 2>/dev/null)" || [ -z "$out" ]; then
    row "1b" "不通过" "docker compose ps 无输出（服务未启动或不在 compose 目录）"
  else
    bad=""
    while read -r svc state health; do
      [ -z "$svc" ] && continue
      if [ "$state" != running ] || { [ -n "${health:-}" ] && [ "$health" != healthy ]; }; then bad="$bad $svc"; fi
    done <<< "$out"
    for svc in backend frontend; do
      echo "$out" | grep -q "^$svc " || bad="$bad $svc(未运行)"
    done
    if [ -z "$bad" ]; then row "1b" "通过" "各服务 running/healthy"
    else row "1b" "不通过" "未就绪：$bad"; fi
  fi

  # 3 调试端口
  if out="$(docker compose port backend 8000 2>/dev/null)" && [ -n "$out" ]; then
    row "3" "不通过" "后端 8000 端口仍映射到宿主机（用 deploy/prod/docker-compose.override.yml）"
  else row "3" "通过" "后端调试端口未暴露"; fi

  # 4 数据库账号非超级用户
  local pgu
  pgu="$(env_flag POSTGRES_USER)"; pgu="${pgu:-consult}"
  if out="$(docker compose exec -T postgres psql -U "$pgu" -d postgres -Atc "select rolname||'|'||rolsuper from pg_roles where rolname like 'consult_%'" 2>/dev/null)" && [ -n "$out" ]; then
    bad="$(echo "$out" | tr -d '\r' | grep '|t$' | cut -d'|' -f1 | tr '\n' ' ')"
    if [ -z "$bad" ]; then row "4" "通过" "consult_% 账号均非超级用户"
    else row "4" "不通过" "超级用户：$bad"; fi
  else row "4" "不通过" "查不到 consult_% 账号（postgres 未运行或账号未建；排查：docker compose exec postgres psql -U $pgu -d postgres -c \"\du consult_*\"）"; fi

  # 8 前半：备份 cron 与最近一次备份
  if crontab -l 2>/dev/null | grep -v '^[[:space:]]*#' | grep -q 'scripts/backup.sh'; then row "8a" "通过" "当前账号 crontab 有 backup.sh"
  else row "8a" "不通过" "当前账号 crontab 没有 backup.sh（见 docs/备份与恢复.md；若配在别的账号下，用 sudo crontab -l -u <运行账号> 查看）"; fi
  line="$(find "$BACKUP_ROOT" -mindepth 2 -maxdepth 2 -name manifest.json -mtime -2 2>/dev/null | head -n1)"
  if [ -n "$line" ]; then row "8b" "通过" "$BACKUP_ROOT 下 48 小时内有成功备份"
  else row "8b" "不通过" "$BACKUP_ROOT 下 48 小时内没有带 manifest.json 的备份（--backup-dir 指定目录）"; fi
  row "8c" "需人工" "恢复演练：bash scripts/restore_drill.sh <最近备份目录>，输出“演练通过”"

  # 10 审计链
  if docker compose exec -T backend python -m app.cli verify-audit >/dev/null 2>&1; then row "10" "通过" "verify-audit 通过"
  else row "10" "不通过" "verify-audit 未通过：docker compose exec backend python -m app.cli verify-audit 看详情"; fi

  # 迁移在 head（主链 + 知识区链）
  if out="$(docker compose exec -T backend python - 2>/dev/null <<'PY'
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from app.core.db import engine, kb_engine
from app.core.migrate import alembic_config

for chain, eng, table in (("main", engine, "alembic_version"), ("kb", kb_engine, "alembic_version_kb")):
    heads = set(ScriptDirectory.from_config(alembic_config(None, chain)).get_heads())
    with eng.connect() as conn:
        cur = set(MigrationContext.configure(conn, opts={"version_table": table}).get_current_heads())
    print(chain, "ok" if cur == heads else "behind")
PY
)"; then
    v="$(echo "$out" | tr -d '\r')"
    if echo "$v" | grep -q '^main ok$' && echo "$v" | grep -q '^kb ok$'; then row "mig" "通过" "主链、知识区链均在 head"
    else row "mig" "不通过" "迁移未到 head：$(echo "$v" | grep behind | cut -d' ' -f1 | tr '\n' ' ')（docker compose exec backend python -m app.core.migrate）"; fi
  else row "mig" "不通过" "读不到迁移版本（后端未运行？）"; fi

  # 需人工
  row "2" "需人工" "证书为公司 CA 签发、HTTP 跳转：curl -I http://<域名>/ 返回 301；浏览器无告警"
  row "6" "需人工" "防火墙：入站只有 443(80)、堡垒机 22；出站只有模型平台、备份、日志（公司网络策略）"
  row "7" "需人工" "磁盘加密、防病毒、NTP：timedatectl 显示已同步；公司终端安全确认"
  row "9" "需人工" "KMS 主密钥、TOTP 密钥、备份口令已离线保存：负责人确认"
  row "11" "需人工" "监控告警能收到：按 docs/监控.md 触发一次测试告警"
  row "12" "需人工" "公司上线前渗透检查完成：公司安全部门"
  row "13" "需人工" "严格档真实模型一轮（虚拟数据）占位符检查拦截率：开发计划 S5"
}

# 承诺兑现（#1948，总体规划 G2）：docs/客户数据告知模板与合同条款.md 每条承诺 → 后端测试名、功能入口。
# 一行一条：编号|承诺|测试（文件::函数，空格分隔，至少一条）|功能入口。缺测试文件或函数即不通过。
PROMISES='P1|安全事件发现后 24 小时内通知甲方（附件二第七节、第 X.2 条第 6 款）|test_client_requests_g2.py::test_due_five_working_days_and_incident_24h test_client_requests_g2.py::test_incident_overdue_escalates_to_lead_and_done_records_notice|POST /api/projects/{code}/client-requests（kind=incident）
P2|客户书面要求 5 个工作日内落实（附件一第八节、第 X.2 条第 4 款）|test_client_requests_g2.py::test_due_five_working_days_and_incident_24h test_client_requests_g2.py::test_change_to_strict_closes_request_and_takes_effect|POST /api/projects/{code}/client-requests、/tier
P3|验收后保留 6 个月（附件一第六节、第 X.3 条第 1 款）|test_retention.py::test_manager_registers_acceptance_and_retention test_retention.py::test_retention_report_cli|POST /api/projects/{code}/acceptance；cli retention-report
P4|人工确认后删除并出具删除记录（第 X.3 条第 2 款、附件二第六节）|test_deletion_certificate.py::test_certificate_export_and_ledger test_deletion_records.py::test_lead_exports_deletion_records_docx|GET /api/deletions/{id}/certificate；删除记录导出
P5|提供本项目资料访问记录摘要（附件一第八节、第 X.2 条第 5 款）|test_client_requests_g2.py::test_access_summary_counts_only_no_detail|GET /api/projects/{code}/access-summary
P6|法定工作底稿保留例外（第 X.3 条第 4 款）|test_statutory_hold.py::test_purge_keeps_statutory_deliverable test_statutory_hold.py::test_statutory_hold_permissions_and_validation|POST /api/projects/{code}/deliverables/{d}/statutory-hold
P7|严格档只收客户签字的去标识摘要卡（附件二第四节，红线 5）|test_summary_cards.py::test_upload_requires_client_sign_ref test_summary_cards.py::test_standard_tier_refused_and_deletion_purges|POST /api/projects/{code}/summary-cards'

check_promises() {
  local id text tests entry t file fn miss
  while IFS='|' read -r id text tests entry; do
    [ -z "$id" ] && continue
    miss=""
    for t in $tests; do
      file="$REPO_ROOT/backend/tests/${t%%::*}"; fn="${t#*::}"
      grep -qE "^(async )?def $fn\(" "$file" 2>/dev/null || miss="$miss $t"
    done
    if [ -z "$miss" ]; then row "$id" "通过" "$text → $tests；入口 $entry"
    else row "$id" "不通过" "$text 缺测试：$miss（backend/tests 下补测试或改本表）"; fi
  done <<< "$PROMISES"
}

echo "上线前检查（口径：$MODE）"
printf '%-6s %-8s %s\n' "编号" "判定" "说明"
if [ "$ONLY_PROMISES" = 1 ]; then
  check_promises
else
  check_env
  if [ "$ONLY_ENV" = 0 ]; then check_runtime; echo "— 承诺兑现 —"; check_promises; fi
fi
echo "不通过 $FAIL 项"
[ "$FAIL" -gt 255 ] && FAIL=255
exit "$FAIL"
