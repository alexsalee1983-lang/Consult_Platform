#!/bin/bash
# #2609 知识近 N 小时驳回记录按原因类别、来源家族分类（只读 SELECT，不改库，不输出正文）。
# 在部署机仓库根目录跑：bash scripts/kb_reject_breakdown.sh [小时数，默认 24] > ~/kb_reject_breakdown.txt
# 输出：原因类别 Top10（条数 + 示例条目编号 ≤5）、原因 × 来源家族（source_type/layer/doc_type）前 20 组合、驳回人角色分布。
# 原因类别 = 驳回意见去掉数字和条目编号后的前 40 字（Agent 退回意见是程序模板，能聚成类）+ findings.rules_failed 首项；
# 不读 comment 之外的正文。环境变量 KB_APP_DIR（默认 $HOME/consult_platform_m1）、KB_DB_ENV（默认 KB_DATABASE_URL）。
set -u
H=${1:-24}
D=${KB_APP_DIR:-$HOME/consult_platform_m1}
cd "$D" && docker compose exec -T -e KB_RATE_DB_ENV="${KB_DB_ENV:-KB_DATABASE_URL}" -e H="$H" backend python - <<'PY'
import os, re
from collections import Counter, defaultdict
from sqlalchemy import create_engine, text
e = create_engine(os.environ[os.environ.get('KB_RATE_DB_ENV', 'KB_DATABASE_URL')])
H = int(os.environ['H'])
sql = text("""select i.doc_id, i.layer, i.doc_type, v.source_type, r.review_role, r.comment,
  r.findings->'rules_failed' as rf
  from kb_reviews r join kb_versions v on v.id=r.version_id join kb_items i on i.id=v.item_id
  where v.status='rejected' and r.decision='reject' and r.created_at > now() - make_interval(hours => :h)""")
def cat(c, rf):
    c = re.sub(r'[A-Za-z]{1,6}-[A-Za-z0-9-]+', '<编号>', c or '')
    c = re.sub(r'\d+', 'N', c)[:40] or '(无意见)'
    first = ''
    if isinstance(rf, list) and rf:
        first = str(rf[0])
    elif isinstance(rf, str) and rf not in ('', 'null', '[]'):
        first = rf[:30]
    return f"{c} | 规则:{first}" if first else c
reason, fam, role = Counter(), Counter(), Counter()
ex = defaultdict(list)
with e.connect() as c:
    rows = c.execute(sql, {"h": H}).all()
for doc, layer, dt, st, rl, cm, rf in rows:
    k = cat(cm, rf)
    reason[k] += 1; role[rl] += 1; fam[(k, f"{st}/{layer}/{dt}")] += 1
    if len(ex[k]) < 5: ex[k].append(doc)
print(f"近 {H} 小时驳回记录 {len(rows)} 条（同一版本多条驳回分别计）")
print("## 原因类别 Top10")
for k, n in reason.most_common(10):
    print(f"{n}\t{k}\t例：{','.join(ex[k])}")
print("## 原因 × 来源家族 前20")
for (k, f), n in fam.most_common(20):
    print(f"{n}\t{f}\t{k}")
print("## 驳回角色")
for k, n in role.most_common():
    print(f"{n}\t{k}")
PY
