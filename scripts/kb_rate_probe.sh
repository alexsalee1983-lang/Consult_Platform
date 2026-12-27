#!/bin/bash
# #1722 知识流水线采样探针（#2182 收进仓库；原为试用机未跟踪文件，12-24 被 git pull 清掉致断流 27 小时）。
# cron 每 15 分钟跑一次：只读 SELECT 计数，往 kb_rate.log 追加一行。
#   */15 * * * * bash $HOME/consult_platform_m1/scripts/kb_rate_probe.sh >> $HOME/cp-logs/1722/kb_rate_cron.log 2>&1
# 环境变量（都可不设，默认是试用机布局）：
#   KB_RATE_LOG_DIR  kb_rate.log 所在目录        默认 $HOME/cp-logs/1722
#   KB_APP_DIR       docker compose 项目目录      默认 $HOME/consult_platform_m1
#   KB_DB_ENV        backend 容器里存知识库连接串的变量名  默认 KB_DATABASE_URL（只在容器内读，不打印）
#   KB_RATE_BACKUP   每次先备份 kb_rate.log 一份  默认 1
# 字段：in_review/published = kb_versions 状态计数；manual_open = 在审且平台审核已 approve 的版本数；
#       handled15m = 近 15 分钟 kb_reviews 行数。
# 失败时也写一行 “<时间> probe_error ...”，kb_rate_post.sh 会把它贴出去，不再静默断流。
set -u
L=${KB_RATE_LOG_DIR:-$HOME/cp-logs/1722}
D=${KB_APP_DIR:-$HOME/consult_platform_m1}
DB_ENV=${KB_DB_ENV:-KB_DATABASE_URL}
LOG=$L/kb_rate.log
d=$(date +%Y-%m-%dT%H:%M:%S%z)
mkdir -p "$L"

if [ "${KB_RATE_BACKUP:-1}" = "1" ]; then
  cp -p "$LOG" "$L/kb_rate.log.bak" 2>/dev/null || true
fi

out=$(cd "$D" && timeout 60 docker compose exec -T -e KB_RATE_DB_ENV="$DB_ENV" backend python - <<'PY' 2>/dev/null | tr -d '\r' | tail -1
import os
from sqlalchemy import create_engine, text
e = create_engine(os.environ[os.environ.get('KB_RATE_DB_ENV', 'KB_DATABASE_URL')])
with e.connect() as c:
    v = dict(c.execute(text("select status, count(*) from kb_versions group by 1")).all())
    manual_open = c.execute(text(
        "select count(*) from kb_versions v where v.status='in_review' and exists "
        "(select 1 from kb_reviews r where r.version_id=v.id and r.review_role='platform' and r.decision='approve')"
    )).scalar()
    handled = c.execute(text("select count(*) from kb_reviews where created_at > now() - interval '15 minutes'")).scalar()
print(f"in_review={v.get('in_review',0)} published={v.get('published',0)} manual_open={manual_open} handled15m={handled}")
PY
)

if echo "$out" | grep -Eq '^in_review=[0-9]+ published=[0-9]+ manual_open=[0-9]+ handled15m=[0-9]+$'; then
  echo "$d $out" >> "$LOG"
else
  # 只记长度，不记输出原文（日志不记原文）
  echo "$d probe_error out_len=${#out}" >> "$LOG"
  echo "$(date -Iseconds) probe failed out_len=${#out}" >> "$L/kb_rate_probe_err.log"
fi
