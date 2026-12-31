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
#   #2349 终态口径（原 handled15m 数 kb_reviews.created_at，补全 / 抽检覆盖旧行会刷新、重扫即虚高，已停用）：
#   published_24h = 近 24 小时 published_at；rejected_24h = 状态 rejected 且近 24 小时有驳回记录；
#   resubmitted_24h = 版本号 >1 且近 24 小时提交（驳回后改了再建新版本）；
#   车道存量 candidate = 候选未出结果、sample_pending = 候选里抽检待判。与 app/kb/flow_beat.terminal() 同口径。
#   #2514：return_stuck = 有没有开着的“回传批次连续失败”报警卡（kb_alarms，app/kb/gap_loop.return_stuck），
#   return_stuck_h = 它开了几个小时；统筹心跳据此告警（#2511：12-27 起开着 4 天无人看到）。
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
    day = "now() - interval '24 hours'"
    q = lambda sql: c.execute(text(sql)).scalar()
    pub = q(f"select count(*) from kb_versions where published_at > {day}")
    rej = q("select count(*) from kb_versions v where v.status='rejected' and exists (select 1 from kb_reviews r "
            f"where r.version_id=v.id and r.decision='reject' and r.created_at > {day})")
    resub = q(f"select count(*) from kb_versions where version > 1 and submitted_at > {day}")
    cand = q("select count(*) from kb_versions where status='candidate' and candidate_result=''")
    samp = q("select count(*) from kb_versions where status='candidate' and sample_state='pending'")
    rs = q("select min(created_at) from kb_alarms where kind='return_stuck' and status='open'")
from datetime import datetime, timezone
rs_h = int((datetime.now(timezone.utc) - (rs if rs.tzinfo else rs.replace(tzinfo=timezone.utc))).total_seconds() // 3600) if rs else 0
print(f"in_review={v.get('in_review',0)} published={v.get('published',0)} manual_open={manual_open} "
      f"published_24h={pub} rejected_24h={rej} resubmitted_24h={resub} candidate={cand} sample_pending={samp} "
      f"return_stuck={int(rs is not None)} return_stuck_h={max(rs_h, 0)}")
PY
)

if echo "$out" | grep -Eq '^in_review=[0-9]+ published=[0-9]+ manual_open=[0-9]+ published_24h=[0-9]+ rejected_24h=[0-9]+ resubmitted_24h=[0-9]+ candidate=[0-9]+ sample_pending=[0-9]+ return_stuck=[01] return_stuck_h=[0-9]+$'; then
  echo "$d $out" >> "$LOG"
else
  # 只记长度，不记输出原文（日志不记原文）
  echo "$d probe_error out_len=${#out}" >> "$LOG"
  echo "$(date -Iseconds) probe failed out_len=${#out}" >> "$L/kb_rate_probe_err.log"
fi
