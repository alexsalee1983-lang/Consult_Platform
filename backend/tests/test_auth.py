"""登录、会话、CSRF、锁定、初始账号。对应 M1 验收“未登录不能访问任何接口”。"""
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import sessions
from app.core.bootstrap import BootstrapError, check_settings, ensure_initial_users
from app.core.config import Settings
from app.core.db import SessionLocal
from app.core.security import PasswordPolicyError, check_password_policy
from app.main import app
from app.models import AuditLog, User

from .conftest import TEST_PASSWORD, TEST_USER, login, totp_code

PUBLIC_PATHS_FOR_CSRF = {"/api/auth/login"}   # 登录前还没有会话和令牌

# 所有业务接口：未登录一律 401。新增接口时加到这里。
PROTECTED = [
    ("GET", "/api/model-status"),                                 # 总成附录 F.3 模型不可用降级
    ("POST", "/api/model-status/jobs/1/resubmit"),
    ("POST", "/api/model-status/jobs/1/handwrite"),
    ("GET", "/api/projects"),
    ("GET", "/api/portfolio"),
    ("GET", "/api/portfolio/team-load"),
    ("GET", "/api/practice"),                                     # 六期 #1251 练习项目
    ("POST", "/api/practice/reset"),
    ("POST", "/api/client-errors"),                               # 六期 A184 前端错误上报
    ("POST", "/api/client-perf"),                                 # 六期 A251 前端交互耗时上报
    ("POST", "/api/client-perf/batch"),                           # 六期 F.11（#1844）批量上报
    ("GET", "/api/projects/BANK-A/intake"),                       # 四期 A32 立项与合同要点卡
    ("POST", "/api/projects/BANK-A/intake/basis"),
    ("PUT", "/api/projects/BANK-A/intake/card"),
    ("POST", "/api/projects/BANK-A/intake/authorizations"),
    ("GET", "/api/projects/BANK-A/intake/authorizations"),            # 六期 A104 授权台账只读、签字页核验、承诺签回
    ("POST", "/api/projects/BANK-A/intake/signature"),
    ("GET", "/api/projects/BANK-A/materials"),   # 六期 A108 资料清单台账
    ("POST", "/api/projects/BANK-A/materials/intake"),
    ("PUT", "/api/projects/BANK-A/materials/M-01"),
    ("PUT", "/api/projects/BANK-A/materials/M-01/due"),
    ("POST", "/api/projects/BANK-A/materials/chase"),
    ("POST", "/api/projects/BANK-A/materials/chases/1/send"),
    ("PUT", "/api/projects/BANK-A/intake/promise"),
    ("POST", "/api/projects/BANK-A/early-start/approve"),
    ("GET", "/api/early-starts"),
    ("GET", "/api/indicators"),
    ("GET", "/api/indicators/quarter"),
    ("POST", "/api/indicators/quarter/archive"),
    ("GET", "/api/quality-incidents"),
    ("GET", "/api/kb/poison"),
    ("GET", "/api/kb/poison/1"),
    ("POST", "/api/kb/poison/report"),
    ("POST", "/api/kb/gaps/1/pass"),                                    # 五期 B45 萃取题、征集卡转给别人
    ("POST", "/api/kb/gaps/1/purchase"),                                # #1234 K2 决定采购
    ("POST", "/api/kb/poison/1/propose"),
    ("POST", "/api/kb/poison/1/decide"),
    ("POST", "/api/kb/poison/1/notice"),
    ("POST", "/api/kb/poison/versions/1/corroborate"),
    ("POST", "/api/quality-incidents"),
    ("GET", "/api/quality-incidents/1"),
    ("POST", "/api/quality-incidents/1/events"),
    ("GET", "/api/agent-md/BANK-A/versions"),
    ("GET", "/api/agent-md/BANK-A/versions/abc"),
    ("POST", "/api/agent-md/BANK-A/unpin"),
    ("GET", "/api/my-tasks"),
    ("GET", "/api/me/proxy"),                                     # 六期 #1767 代理期
    ("PUT", "/api/me/proxy"),
    ("DELETE", "/api/me/proxy"),
    ("GET", "/api/notifications"),
    ("POST", "/api/notifications/read"),
    ("GET", "/api/events"),
    ("GET", "/api/my-tasks/group"),
    ("GET", "/api/my-tasks/locate?kind=kb_gap&ref_id=1"),
    ("GET", "/api/my-tasks/meetings"),
    ("POST", "/api/my-tasks/return"),
    ("POST", "/api/my-tasks/trade"),
    ("GET", "/api/expert-bench/cards"),
    ("POST", "/api/expert-bench/cards/1/answer"),
    ("POST", "/api/expert-bench/deid-preview"),
    ("GET", "/api/expert-bench/compare/1"),
    ("POST", "/api/expert-bench/cards/1/revise"),
    ("GET", "/api/expert-bench/groups"),
    ("POST", "/api/expert-bench/batch-approve"),
    ("GET", "/api/expert-bench/profile"),
    ("PUT", "/api/expert-bench/profile"),
    ("GET", "/api/projects/BANK-A"),
    ("GET", "/api/projects/BANK-A/panorama"),
    ("GET", "/api/projects/BANK-A/node-states"),   # 六期 issue 1498 节点状态（该谁动手）
    ("GET", "/api/projects/BANK-A/cockpit"),   # 六期 A183 续驾驶舱首屏聚合
    ("GET", "/api/projects/BANK-A/timeline"),   # 六期 A197 动态时间线
    ("GET", "/api/projects/BANK-A/presence?kind=deliverable&obj=D3"),   # 六期 #1859 正在编辑
    ("POST", "/api/projects/BANK-A/presence"),
    ("DELETE", "/api/projects/BANK-A/presence?kind=deliverable&obj=D3&section=s1"),
    ("POST", "/api/projects"),
    ("GET", "/api/catalog/products"),
    ("GET", "/api/confirmations"),
    ("POST", "/api/confirmations/1/resolve"),
    ("GET", "/api/admin/usage"),
    ("GET", "/api/admin/models"),
    ("GET", "/api/admin/config-registry"),
    ("GET", "/api/admin/config-registry/runtime/versions"),
    ("GET", "/api/admin/config-registry/eval-gate"),
    ("POST", "/api/admin/config-registry/runtime"),
    ("POST", "/api/admin/config-registry/runtime/rollback"),
    ("GET", "/api/settings/rules"),
    ("POST", "/api/settings/rules"),
    ("POST", "/api/settings/rules/rollback"),
    ("POST", "/api/settings/rules/writable-default"),
    ("POST", "/api/settings/rules/fieldlist"),
    ("GET", "/api/settings/approvals"),
    ("POST", "/api/settings/approvals/1/approve"),
    ("POST", "/api/settings/approvals/1/reject"),
    ("GET", "/api/admin/agent-grants"),
    ("GET", "/api/agents"),
    ("POST", "/api/agents/x/tools/y"),
    ("GET", "/api/projects/BANK-A/conversations"),
    ("POST", "/api/projects/BANK-A/conversations"),
    ("GET", "/api/conversations/1"),
    ("POST", "/api/conversations/1/messages"),
    ("POST", "/api/conversations/1/handoff"),
    ("POST", "/api/conversations/1/landings/1"),                   # 五期 A63 落地卡
    ("GET", "/api/projects/BANK-A/landings"),
    ("POST", "/api/kb/ask"),                                        # 五期 A63 公司知识问答
    ("POST", "/api/gateway/check"),
    ("GET", "/api/audit"),
    ("GET", "/api/audit/verify"),
    ("GET", "/api/audit/meta"),
    ("GET", "/api/audit/export"),
    ("GET", "/api/audit/status"),
    ("GET", "/api/audit/trend"),                                    # 六期 #2009 近 7 天事件按类别
    ("GET", "/api/audit/heads"),
    ("GET", "/api/audit/count"),                                    # 六期 #2448 事件表“共 N 条”
    ("GET", "/api/audit/chain-status"),
    ("GET", "/api/audit/deletions"),
    ("GET", "/api/auth/me"),
    ("POST", "/api/auth/logout"),
    ("GET", "/api/projects/BANK-A/members"),
    ("GET", "/api/projects/BANK-A/members/x/work"),
    ("GET", "/api/projects/BANK-A/team"),                     # issue 1531 A231 团队成员时间线
    ("GET", "/api/projects/BANK-A/field-matrix"),
    ("PATCH", "/api/projects/BANK-A"),
    ("GET", "/api/projects/BANK-A/key-persons"),
    ("POST", "/api/projects/BANK-A/key-persons"),
    ("PATCH", "/api/projects/BANK-A/key-persons/1"),
    ("DELETE", "/api/projects/BANK-A/key-persons/1"),
    ("POST", "/api/projects/BANK-A/key-persons/1/leave"),
    ("GET", "/api/projects/BANK-A/client-requests"),            # #1237 G2 客户要求与安全事件台账
    ("POST", "/api/projects/BANK-A/client-requests"),
    ("POST", "/api/projects/BANK-A/client-requests/1/done"),
    ("POST", "/api/projects/BANK-A/tier"),
    ("GET", "/api/projects/BANK-A/access-summary"),
    ("GET", "/api/projects/BANK-A/evidences"),
    ("GET", "/api/projects/BANK-A/evidences/I-01"),
    ("POST", "/api/projects/BANK-A/documents"),
    ("POST", "/api/projects/BANK-A/notes"),
    ("POST", "/api/projects/BANK-A/notes/extract"),
    ("POST", "/api/projects/BANK-A/evidences/I-01/local-only"),
    ("PATCH", "/api/projects/BANK-A/evidences/I-01"),
    ("DELETE", "/api/projects/BANK-A/evidences/I-01"),
    ("GET", "/api/projects/BANK-A/consents"),
    ("POST", "/api/projects/BANK-A/consents"),
    ("POST", "/api/projects/BANK-A/consents/1/revoke"),
    ("GET", "/api/projects/BANK-A/summary-cards"),
    ("GET", "/api/projects/BANK-A/summary-cards/template"),
    ("POST", "/api/projects/BANK-A/summary-cards"),
    ("POST", "/api/projects/BANK-A/summary-cards/S-01/withdraw"),
    ("GET", "/api/projects/BANK-A/survey/questions"),
    ("GET", "/api/projects/BANK-A/survey/packs"),
    ("POST", "/api/projects/BANK-A/survey/packs/P-01/results"),
    ("GET", "/api/projects/BANK-A/survey/packs/P-01/client.xlsx"),   # 六期 A107
    ("GET", "/api/projects/BANK-A/survey/materials/client.xlsx"),
    ("GET", "/api/projects/BANK-A/survey/facts"),
    ("GET", "/api/projects/BANK-A/mid-basis"),                       # 六期 A243
    ("GET", "/api/projects/BANK-A/research/sessions/1/brief"),          # 六期 A239
    ("GET", "/api/projects/BANK-A/research/sessions/1/ledger"),
    ("GET", "/api/projects/BANK-A/research/sessions/1/hints"),          # 六期 #1786
    ("POST", "/api/projects/BANK-A/survey/facts/1/confirm"),
    ("GET", "/api/projects/BANK-A/survey/pool"),
    ("GET", "/api/projects/BANK-A/survey/spot-checks"),
    ("POST", "/api/projects/BANK-A/survey/facts/1/spot-check"),
    ("POST", "/api/projects/BANK-A/survey/facts/1/need-evidence"),   # 五期 A60
    ("POST", "/api/projects/BANK-A/survey/facts/1/revise"),          # 六期 #1186 改事实
    ("POST", "/api/projects/BANK-A/survey/selfeval"),
    ("GET", "/api/projects/BANK-A/survey/selfeval"),
    ("POST", "/api/projects/BANK-A/survey/selfeval/S-01/sent"),
    ("POST", "/api/projects/BANK-A/survey/selfeval/S-01/dispatch"),
    ("POST", "/api/projects/BANK-A/survey/selfeval/dispatch-all"),
    ("GET", "/api/projects/BANK-A/survey/selfeval/S-01/template.xlsx"),
    ("POST", "/api/projects/BANK-A/survey/selfeval/S-01/import"),
    ("POST", "/api/projects/BANK-A/survey/selfeval/S-01/import-xlsx"),
    ("DELETE", "/api/projects/BANK-A/survey/selfeval/S-01/import"),
    ("GET", "/api/projects/BANK-A/survey/agenda"),
    ("GET", "/api/projects/BANK-A/survey/interview-plan"),               # 六期 A106
    ("POST", "/api/projects/BANK-A/survey/interview-plan/schedule"),
    ("GET", "/api/projects/BANK-A/survey/interview-plan/inputs"),
    ("GET", "/api/projects/BANK-A/survey/interview-plan/saved"),
    ("PUT", "/api/projects/BANK-A/survey/interview-plan/saved"),
    ("POST", "/api/projects/BANK-A/survey/interview-plan/saved/send"),
    ("POST", "/api/projects/BANK-A/survey/interview-plan/saved/confirm"),
    ("GET", "/api/projects/BANK-A/survey/interview-plan/plan-entries"),
    ("GET", "/api/projects/BANK-A/survey/interview-plan/export"),
    ("GET", "/api/projects/BANK-A/survey/interview-plan/saved/download"),   # issue 1825
    ("GET", "/api/projects/BANK-A/survey/onsite?role=x"),               # 六期 A109
    ("POST", "/api/projects/BANK-A/survey/onsite/today"),
    ("GET", "/api/projects/BANK-A/survey/onsite/observe-guide"),        # 六期 issue 1687 观察要点抽屉
    ("POST", "/api/projects/BANK-A/survey/onsite/mask"),
    ("POST", "/api/projects/BANK-A/survey/onsite/finish"),
    ("POST", "/api/projects/BANK-A/survey/onsite/lock"),                # 六期 #1090 C11 访谈记录锁
    ("DELETE", "/api/projects/BANK-A/survey/onsite/lock?role=x&day=2027-03-08"),
    ("GET", "/api/projects/BANK-A/survey/d2"),             # 五期 A58
    ("PUT", "/api/projects/BANK-A/survey/d2/basis"),
    ("GET", "/api/projects/BANK-A/survey/d2/pack"),         # 五期 A59
    ("POST", "/api/projects/BANK-A/survey/prep"),           # 六期 A105
    ("GET", "/api/projects/BANK-A/survey/prep"),
    ("GET", "/api/projects/BANK-A/survey/prep/bank"),
    ("POST", "/api/projects/BANK-A/survey/prep/items"),
    ("GET", "/api/projects/BANK-A/survey/prep/items/1"),
    ("PATCH", "/api/projects/BANK-A/survey/prep/items/1"),
    ("POST", "/api/projects/BANK-A/survey/prep/items/1/delete"),
    ("POST", "/api/projects/BANK-A/survey/prep/items/1/restore"),
    ("GET", "/api/projects/BANK-A/survey/q"),                # 六期 A241
    ("PATCH", "/api/projects/BANK-A/survey/q/items/1"),
    ("POST", "/api/projects/BANK-A/survey/q/order"),
    ("GET", "/api/projects/BANK-A/survey/q/bank"),
    ("POST", "/api/projects/BANK-A/survey/q/items"),
    ("POST", "/api/projects/BANK-A/survey/q/items/1/confirm"),
    ("GET", "/api/projects/BANK-A/survey/q/items/1/impact"),
    ("POST", "/api/projects/BANK-A/survey/q/items/1/remove"),
    ("GET", "/api/projects/BANK-A/survey/q/issue.xlsx"),
    ("GET", "/api/projects/BANK-A/survey/prep/map"),          # 六期 E5 信息源地图
    ("POST", "/api/projects/BANK-A/survey/prep/map/na"),
    ("POST", "/api/projects/BANK-A/survey/prep/map/na/restore"),
    ("POST", "/api/projects/BANK-A/survey/prep/map/cell"),             # issue 1687 人改格与恢复 Agent 版本
    ("POST", "/api/projects/BANK-A/survey/prep/map/cell/restore"),
    ("POST", "/api/projects/BANK-A/survey/prep/map/reset"),
    ("GET", "/api/projects/BANK-A/deliverables/D4"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/statutory-hold"),   # 六期 #1237 G2 第 8 条
    ("GET", "/api/projects/BANK-A/deliverables/D4/errata"),       # 四期 A31②
    ("GET", "/api/projects/BANK-A/deliverables/D4/basis"),        # 五期 A21
    ("POST", "/api/projects/BANK-A/deliverables/D4/correction"),
    ("GET", "/api/projects/BANK-A/baseline"),
    ("GET", "/api/projects/BANK-A/outputs"),                       # 四期 A33
    ("GET", "/api/projects/BANK-A/outputs/export?stage=启动"),
    ("GET", "/api/projects/BANK-A/outputs/export"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/review-list"),                 # 四期 A35
    ("POST", "/api/projects/BANK-A/deliverables/D4/sections/1/intent"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/refresh"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/sections/1/rollback"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/pages"),                       # 四期 A35③
    ("POST", "/api/projects/BANK-A/deliverables/D4/pages/1"),
    ("GET", "/api/projects/BANK-A/components/findings"),
    ("POST", "/api/projects/BANK-A/components/findings/F-01"),
    ("GET", "/api/projects/BANK-A/kb-line"),
    ("GET", "/api/projects/BANK-A/kb-precheck"),
    ("POST", "/api/projects/BANK-A/kb-precheck/fill"),
    ("POST", "/api/projects/BANK-A/kb-precheck/decide"),           # #1128 知识取舍：业务负责人决定、项目经理补充意见
    ("POST", "/api/projects/BANK-A/kb-precheck/note"),
    ("GET", "/api/kb-tradeoffs"),
    ("GET", "/api/projects/BANK-A/carryover"),                     # #1299 承接上一期去标识结论
    ("GET", "/api/projects/BANK-A/depth"),                         # #1128 咨询档位与改档
    ("POST", "/api/projects/BANK-A/depth"),
    ("GET", "/api/projects/BANK-A/deliverables/D7/kb-writable"),
    ("GET", "/api/projects/BANK-A/deliverables/D7/sections/1/kb-slots"),                # 六期 B48①
    ("POST", "/api/projects/BANK-A/deliverables/D7/sections/1/kb-slots/S1/gap"),
    ("GET", "/api/projects/BANK-A/assessment"),
    ("GET", "/api/projects/BANK-A/confirmations"),
    ("PUT", "/api/projects/BANK-A/deliverables/D4/outline"),
    ("GET", "/api/projects/BANK-A/deliverables/D1/form"),      # 四期 A14
    ("POST", "/api/projects/BANK-A/deliverables/D1/form"),
    ("POST", "/api/projects/BANK-A/deliverables/D1/form/import"),   # 四期 A28②
    ("GET", "/api/projects/BANK-A/deliverables/D1/form/import"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/form"),      # 路由覆盖检查按 {dcode}=D4 具体化
    ("POST", "/api/projects/BANK-A/deliverables/D4/form"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/form/import"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/form/import"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/revision-candidates"),   # 三期 F4
    ("GET", "/api/revision-features/summary"),   # 四期 F4②
    ("GET", "/api/extraction/questions"),   # 四期 F4③
    ("POST", "/api/extraction/questions/1/answer"),
    ("POST", "/api/extraction/questions/1/skip"),
    ("POST", "/api/extraction/questions/1/endorse"),   # 五期 B46
    ("GET", "/api/ask-now/1"),   # 六期 B49
    ("POST", "/api/ask-now/1/answer"),
    ("GET", "/api/interviews/1"),
    ("POST", "/api/interviews/1/transcript"),
    ("POST", "/api/interviews/1/confirm"),
    ("POST", "/api/interviews/1/return"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/sections/1"),
    ("PUT", "/api/projects/BANK-A/deliverables/D4/sections/1"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/sections/1/assist"),   # 三期 A15 写稿助手
    ("GET", "/api/projects/BANK-A/deliverables/D4/sections/1/kb-suggest"),   # 四期 A32 知识侧栏
    ("POST", "/api/projects/BANK-A/deliverables/D4/word-return"),   # 四期 A32 Word 回传
    ("POST", "/api/projects/BANK-A/deliverables/D4/component-return"),   # 四期 A43 下载改完传回
    ("GET", "/api/projects/BANK-A/confirmations/evidence"),   # 四期 A32 确认卡证据并排
    ("GET", "/api/projects/BANK-A/cards"),   # 五期 A65 统一卡片
    ("POST", "/api/projects/BANK-A/deliverables/D4/cards/accept-recommended"),   # 五期 A54 全部按推荐处理
    ("GET", "/api/projects/BANK-A/cards/spot-checks"),   # 五期 A67 卡片抽检
    ("POST", "/api/projects/BANK-A/cards/1/spot-check"),
    ("GET", "/api/projects/BANK-A/analysis-desk"),   # 五期 A74 分析页判断台
    ("POST", "/api/projects/BANK-A/analysis-desk/findings/F-01"),
    ("GET", "/api/projects/BANK-A/gap-judgement"),   # 六期 A112 差距判定清单
    ("POST", "/api/projects/BANK-A/gap-judgement/F-01"),
    ("GET", "/api/projects/BANK-A/policy-pack"),   # 六期 A116 D6 制度包清单页
    ("POST", "/api/projects/BANK-A/policy-pack/add"),
    ("POST", "/api/projects/BANK-A/policy-pack/files/1/remove"),
    ("POST", "/api/projects/BANK-A/policy-pack/files/1/rename"),
    ("POST", "/api/projects/BANK-A/policy-pack/files/1/mark"),
    ("POST", "/api/projects/BANK-A/policy-pack/comments"),
    ("POST", "/api/projects/BANK-A/policy-pack/files/1/comments/W0-1/decide"),
    ("GET", "/api/projects/BANK-A/tradeoffs"),   # 六期 A114 方案取舍
    ("POST", "/api/projects/BANK-A/tradeoffs/generate"),
    ("GET", "/api/projects/BANK-A/tradeoffs/1/preview?choice=A"),
    ("POST", "/api/projects/BANK-A/tradeoffs/1"),
    ("POST", "/api/projects/BANK-A/tradeoffs/1/custom-assess"),   # issue 1273 自定义方案初评
    ("POST", "/api/projects/BANK-A/tradeoffs/1/option"),   # 六期 A244 决策卡
    ("POST", "/api/projects/BANK-A/tradeoffs/1/recommend"),
    ("POST", "/api/projects/BANK-A/tradeoffs/1/decider"),
    ("GET", "/api/projects/BANK-A/post-interview"),   # 六期 A110 访谈后补充
    ("POST", "/api/projects/BANK-A/post-interview/p:1"),
    ("POST", "/api/projects/BANK-A/gap-judgement/reasons"),   # #818 Agent 补理由
    ("GET", "/api/projects/BANK-A/deliverables/D4/export"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/export?format=pptx"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/export/precheck"),
    ("GET", "/api/projects/BANK-A/stages/分析/pack"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/reviews"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/reviews"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/reviews/1"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/reviews/1/waivers"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/signoff"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/signoff/submit"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/signoff/sign"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/signoff/return"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/signoff/resign"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/signoff/review"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/signoff/expert"),   # 六期 #1133 深度档知识专家审阅
    ("POST", "/api/projects/BANK-A/deliverables/D4/signoff/sample"),   # 六期 #1308 标准档签署后专家抽检
    ("GET", "/api/projects/BANK-A/deliverables/D4/review-tier"),      # 六期 #1523 审阅分级
    ("POST", "/api/projects/BANK-A/deliverables/D4/review-tier"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/review/bulk-pass"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/review/pass"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/finalize"),        # 六期 #1606 定稿按审阅分级
    ("POST", "/api/projects/BANK-A/deliverables/D4/signoff/merged"),
    ("POST", "/api/projects/BANK-A/deliverables/D3/signoff/merged"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/signoff/merged"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/revise"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/revise"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/draft-jobs"),             # issue 2476 让 Agent 起草
    ("POST", "/api/projects/BANK-A/deliverables/D4/draft-jobs"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/reopen"),          # issue 1233 工序页重新打开
    ("POST", "/api/projects/BANK-A/deliverables/D4/client-feedback"),
    ("GET", "/api/deliverables/batch-sign"),
    ("GET", "/api/projects/BANK-A/gates/3/sign"),
    ("GET", "/api/projects/BANK-A/gates/sign"),
    ("GET", "/api/projects/BANK-A/customizations"),            # 四期 A30 项目定制项
    ("POST", "/api/projects/BANK-A/customizations"),
    ("POST", "/api/projects/BANK-A/customizations/1/withdraw"),
    ("GET", "/api/projects/BANK-A/change-orders"),             # 五期 A73 需求页：变更单、决定记录、修订指令
    ("POST", "/api/projects/BANK-A/change-orders/1/decide"),
    ("POST", "/api/projects/BANK-A/change-orders/1/impact"),
    ("POST", "/api/projects/BANK-A/change-orders"),                 # 六期 A125 变更登记册：记为变更、变更单导出
    ("GET", "/api/projects/BANK-A/change-orders/1/export.docx"),
    ("GET", "/api/projects/BANK-A/changes/1/impact"),               # 六期 A227 变更条目对照合同基线
    ("GET", "/api/projects/BANK-A/d3/client-confirm"),          # 六期 A111 D3 事实清单客户确认
    ("GET", "/api/projects/BANK-A/d3/client-confirm/export.xlsx"),
    ("POST", "/api/projects/BANK-A/d3/client-confirm/import"),
    ("POST", "/api/projects/BANK-A/d3/client-confirm/items/1"),
    ("GET", "/api/projects/BANK-A/meetings"),                   # 六期 A103 客户会议回流
    ("POST", "/api/projects/BANK-A/meetings"),
    ("GET", "/api/projects/BANK-A/meetings/1"),
    ("POST", "/api/projects/BANK-A/meetings/1/items/1"),
    ("POST", "/api/projects/BANK-A/meetings/1/corrections"),     # 六期 A167 已开的会追加更正
    ("POST", "/api/projects/BANK-A/meetings/1/notes"),           # issue 1231 会上记录
    ("POST", "/api/projects/BANK-A/meetings/1/minutes"),
    ("GET", "/api/projects/BANK-A/meetings/1/minutes"),
    ("GET", "/api/projects/BANK-A/meetings/1/preview"),
    ("POST", "/api/projects/BANK-A/meetings/1/confirm"),
    ("POST", "/api/projects/BANK-A/meetings/1/items/1/tag"),     # 六期 A222 速记标签与回流
    ("POST", "/api/projects/BANK-A/meetings/1/items/1/done"),
    ("GET", "/api/projects/BANK-A/meetings/1/reflow"),
    ("POST", "/api/projects/BANK-A/meetings/1/reflow/commit"),
    ("GET", "/api/projects/BANK-A/meeting-prep/midterm"),
    ("POST", "/api/projects/BANK-A/meeting-prep/midterm/roles"),
    ("POST", "/api/projects/BANK-A/meeting-prep/monthly/agenda"),
    ("GET", "/api/projects/BANK-A/research/sessions"),
    ("POST", "/api/projects/BANK-A/research/legacy/I-01/points"),     # 六期 #1769
    ("GET", "/api/projects/BANK-A/research/tech/1"),
    ("POST", "/api/projects/BANK-A/research/tech/1"),
    ("POST", "/api/projects/BANK-A/research/tech/1/1/correct"),
    ("GET", "/api/research/today"),
    ("POST", "/api/projects/BANK-A/research/sessions"),
    ("GET", "/api/projects/BANK-A/research/sessions/1"),
    ("POST", "/api/projects/BANK-A/research/sessions/1/start"),
    ("POST", "/api/projects/BANK-A/research/sessions/1/notes"),
    ("POST", "/api/projects/BANK-A/research/sessions/1/items/1/checkpoint"),
    ("GET", "/api/projects/BANK-A/research/sessions/1/items/1/history"),     # #1780
    ("POST", "/api/projects/BANK-A/research/sessions/1/items/1/restore"),
    ("GET", "/api/projects/BANK-A/research/points/1/history"),
    ("POST", "/api/projects/BANK-A/research/points/1/restore"),
    ("POST", "/api/projects/BANK-A/research/sessions/1/marks"),
    ("GET", "/api/projects/BANK-A/research/sessions/1/wrap"),
    ("GET", "/api/projects/BANK-A/research/sessions/1/offline.xlsx"),   # issue 1789
    ("GET", "/api/projects/BANK-A/research/sessions/1/pack"),          # issue 2526 场次离线包
    ("GET", "/api/projects/BANK-A/research/asks/written.xlsx"),        # #1846
    ("POST", "/api/projects/BANK-A/research/sessions/1/wrap"),
    ("GET", "/api/projects/BANK-A/research/sessions/1/cofill"),
    ("POST", "/api/projects/BANK-A/research/sessions/1/cofill"),
    ("GET", "/api/projects/BANK-A/research/points"),
    ("POST", "/api/projects/BANK-A/research/points/1"),
    ("POST", "/api/projects/BANK-A/research/points/confirm-all"),
    ("GET", "/api/projects/BANK-A/research/matrix"),
    ("GET", "/api/projects/BANK-A/research/matrix/cell"),
    ("POST", "/api/projects/BANK-A/research/matrix/cell"),
    ("POST", "/api/projects/BANK-A/research/coverage-threshold"),
    ("GET", "/api/projects/BANK-A/research/asks"),
    ("POST", "/api/projects/BANK-A/research/asks/1/transfer"),          # issue 1687 追问转交其他部门
    ("GET", "/api/projects/BANK-A/research/daily"),
    ("GET", "/api/projects/BANK-A/collect/summary"),
    ("GET", "/api/projects/BANK-A/collect/digests"),
    ("POST", "/api/projects/BANK-A/collect/asks/refresh"),
    ("POST", "/api/projects/BANK-A/collect/release"),
    ("POST", "/api/projects/BANK-A/materials/M-01/nudge"),
    ("GET", "/api/projects/BANK-A/research/weekly"),              # issue 1530 调研周报（定制里开）
    ("POST", "/api/projects/BANK-A/customizations/research-weekly"),
    ("GET", "/api/projects/BANK-A/meetings/1/offline"),             # 六期 A130 会后离线确认表、驻场日报
    ("GET", "/api/projects/BANK-A/meetings/1/offline.xlsx"),
    ("POST", "/api/projects/BANK-A/meetings/1/offline/import"),
    ("POST", "/api/projects/BANK-A/meetings/1/offline/apply"),
    ("PUT", "/api/projects/BANK-A/intake/decisions"),
    ("POST", "/api/projects/BANK-A/intake/lock"),
    ("POST", "/api/projects/BANK-A/materials/unlinked/D-01/exclude"),
    ("DELETE", "/api/projects/BANK-A/materials/unlinked/D-01/exclude"),
    ("GET", "/api/projects/BANK-A/d4/workpage"),               # 六期 A113 D4 工作页与中期汇报
    ("GET", "/api/projects/BANK-A/d4/midterm.pptx"),
    ("GET", "/api/projects/BANK-A/d4/midterm-return"),
    ("POST", "/api/projects/BANK-A/d4/midterm-return"),
    ("POST", "/api/projects/BANK-A/d4/midterm-return/items/1"),
    ("GET", "/api/projects/BANK-A/d4/midterm-return/preview"),
    ("POST", "/api/projects/BANK-A/d4/midterm-return/confirm"),
    ("GET", "/api/projects/BANK-A/plan/workpage"),              # 六期 A115 目标方案与实施路线图
    ("GET", "/api/projects/BANK-A/plan/sections/D5/1/writable"),
    ("GET", "/api/projects/BANK-A/plan/export.docx"),
    ("GET", "/api/projects/BANK-A/plan/review.pptx"),
    ("GET", "/api/projects/BANK-A/plan/review-deck"),            # 六期 A246 评审 PPT 工作台
    ("PUT", "/api/projects/BANK-A/plan/review-deck/slides/target"),
    ("POST", "/api/projects/BANK-A/plan/review-deck/slides/target/comments"),
    ("POST", "/api/projects/BANK-A/plan/review-deck/slides/target/stale"),
    ("GET", "/api/projects/BANK-A/plan/review-return"),         # 六期 A117 方案评审回流
    ("POST", "/api/projects/BANK-A/plan/review-return"),
    ("POST", "/api/projects/BANK-A/plan/review-return/opinions"),
    ("POST", "/api/projects/BANK-A/plan/review-return/items/1"),
    ("GET", "/api/projects/BANK-A/plan/review-return/preview"),
    ("POST", "/api/projects/BANK-A/plan/review-return/confirm"),
    ("GET", "/api/projects/BANK-A/plan/timeline/table"),         # 六期 A245 路线图表格编辑 + 程序排程
    ("POST", "/api/projects/BANK-A/plan/timeline/table"),
    ("POST", "/api/projects/BANK-A/plan/timeline/schedule"),
    ("POST", "/api/projects/BANK-A/plan/timeline/restore"),
    ("GET", "/api/projects/BANK-A/closing-report"),             # 六期 A118 D8 结项汇报
    ("POST", "/api/projects/BANK-A/closing-report/draft"),
    ("POST", "/api/projects/BANK-A/closing-report/write"),
    ("POST", "/api/projects/BANK-A/slides-qa/draft"),             # 六期 #1231 汇报材料预判问答
    ("GET", "/api/projects/BANK-A/kickoff-pack"),               # 六期 A102 启动包会前版
    ("GET", "/api/projects/BANK-A/kickoff-pack/export"),
    ("GET", "/api/projects/BANK-A/kickoff-pack/confirm_sheet"),
    ("POST", "/api/projects/BANK-A/kickoff-pack/where/decision"),   # issue 1342 会上 / 会后打标
    ("POST", "/api/projects/BANK-A/meetings/1/returns/sign_in"),     # issue 1342 固定回流材料
    ("GET", "/api/projects/BANK-A/pm"),                          # 六期 A122 项目管理横线
    ("GET", "/api/projects/BANK-A/pm/weekly-report"),
    ("GET", "/api/projects/BANK-A/health"),                      # 六期 #1149 D13 项目卡五灯
    ("GET", "/api/projects/health"),                             # #1422 我的项目卡批量健康
    ("POST", "/api/projects/BANK-A/pm/weekly-report/export"),
    ("GET", "/api/projects/BANK-A/plan/versions"),
    ("POST", "/api/projects/BANK-A/plan/versions"),
    ("GET", "/api/projects/BANK-A/plan/adjust"),                 # 六期 A217 调整计划四步向导
    ("POST", "/api/projects/BANK-A/plan/adjust/preview"),
    ("POST", "/api/projects/BANK-A/plan/adjust/confirm"),
    ("GET", "/api/projects/BANK-A/client-schedule"),
    ("POST", "/api/projects/BANK-A/client-schedule/tasks"),             # issue 1372 客户侧安排
    ("DELETE", "/api/projects/BANK-A/client-schedule/tasks/1"),
    ("POST", "/api/projects/BANK-A/client-schedule/adopt"),
    ("POST", "/api/projects/BANK-A/client-schedule/limit"),
    ("PUT", "/api/projects/BANK-A/client-schedule/prereads"),
    ("DELETE", "/api/projects/BANK-A/client-schedule/prereads/1"),
    ("GET", "/api/projects/BANK-A/client-meetings"),
    ("POST", "/api/projects/BANK-A/client-meetings"),
    ("POST", "/api/projects/BANK-A/client-meetings/启动会"),
    ("POST", "/api/projects/BANK-A/client-meetings/export"),        # issue 2048 导出客户会议表
    ("POST", "/api/projects/BANK-A/docs/export"),                   # issue 2048 导出交付件总表
    ("GET", "/api/projects/BANK-A/handovers"),
    ("POST", "/api/projects/BANK-A/handovers"),
    ("POST", "/api/projects/BANK-A/handovers/1/confirm"),
    ("POST", "/api/projects/BANK-A/gate-signoffs/D4"),
    ("GET", "/api/projects/BANK-A/gate-signoffs/D4/reminder"),
    ("GET", "/api/projects/BANK-A/revision-instructions"),
    ("GET", "/api/projects/BANK-A/profile"),                   # 五期 A56 项目画像
    ("PUT", "/api/projects/BANK-A/profile"),
    ("GET", "/api/projects/BANK-A/facts"),                     # 六期 工序 v2 项目全景
    ("PUT", "/api/projects/BANK-A/facts/risks.risks"),
    ("GET", "/api/projects/BANK-A/facts/risks.risks/revisions"),
    ("GET", "/api/projects/BANK-A/facts/export.xlsx"),                  # 六期 issue 1687 导出项目全景
    ("GET", "/api/projects/BANK-A/facts/risks.risks/impact"),        # 六期 A230 信息源地图（issue 1529）
    ("GET", "/api/projects/BANK-A/sources"),
    ("GET", "/api/projects/BANK-A/departments/impact?name=x"),
    ("POST", "/api/projects/BANK-A/departments/retire"),
    ("GET", "/api/projects/BANK-A/gate0"),                     # 六期 工序 v2 关口 0（#1502）
    ("POST", "/api/projects/BANK-A/gate0/release"),
    ("GET", "/api/projects/BANK-A/ontology-lock"),              # 本体版本锁定（#1584）
    ("POST", "/api/projects/BANK-A/ontology-lock/decide"),
    ("GET", "/api/projects/BANK-A/gates"),                     # 统一三关口与合同映射（#1503）
    ("POST", "/api/projects/BANK-A/gates/1/release"),
    ("PUT", "/api/projects/BANK-A/gates/map"),
    ("GET", "/api/projects/BANK-A/deliverables/D6/files"),      # 五期 A61 多文件交付件
    ("POST", "/api/projects/BANK-A/deliverables/D6/files/change"),
    ("POST", "/api/projects/BANK-A/deliverables/D6/files/export"),
    ("GET", "/api/projects/BANK-A/deliverables/D6/files/export/1"),
    ("GET", "/api/projects/BANK-A/deliverables/D6/files/export/1/download"),
    ("POST", "/api/deliverables/batch-sign"),
    ("POST", "/api/projects/BANK-A/gates/3/sign"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/sections/1/diff"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/sections/1/history"),      # #1780
    ("POST", "/api/projects/BANK-A/deliverables/D4/sections/1/restore"),
    ("POST", "/api/projects/BANK-A/runs"),
    ("GET", "/api/projects/BANK-A/runs"),
    ("GET", "/api/projects/BANK-A/chain"),
    ("GET", "/api/projects/BANK-A/runs/1"),
    ("POST", "/api/projects/BANK-A/runs/1/cancel"),
    ("POST", "/api/projects/BANK-A/runs/facts"),
    ("PUT", "/api/projects/BANK-A/members/x"),
    ("DELETE", "/api/projects/BANK-A/members/x"),
    ("POST", "/api/projects/BANK-A/acceptance"),
    ("GET", "/api/projects/BANK-A/closeout"),
    ("POST", "/api/projects/BANK-A/terminate"),
    ("POST", "/api/projects/BANK-A/pause"),                        # 四期 A42 暂停 / 恢复、批注导入、签字凭证
    ("POST", "/api/projects/BANK-A/resume"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/client-comments"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/comments"),          # 五期 A22
    ("POST", "/api/projects/BANK-A/deliverables/D4/comments/C1"),
    ("GET", "/api/projects/BANK-A/sign-proofs"),
    ("POST", "/api/projects/BANK-A/sign-proofs"),
    ("GET", "/api/settings/templates"),                             # 六期 A168 公司模板审批
    ("POST", "/api/settings/templates"),
    ("GET", "/api/settings/templates/1/trial"),
    ("GET", "/api/settings/templates/1/compare"),
    ("POST", "/api/settings/templates/1/approve"),
    ("POST", "/api/settings/templates/1/reject"),
    ("GET", "/api/settings/templates/candidates"),                  # 六期 A209 新版候选与两级审批
    ("POST", "/api/settings/templates/candidates"),
    ("POST", "/api/settings/templates/1/review"),
    ("POST", "/api/settings/templates/1/expert-ack"),
    ("GET", "/api/settings/templates/kinds"),                       # 六期 A214 模板库五类文本模板
    ("POST", "/api/settings/templates/kinds/notice"),
    ("GET", "/api/settings/template-packs"),                        # 六期 A218 产品模板包
    ("GET", "/api/settings/template-packs/SOC"),
    ("GET", "/api/settings/template-packs/SOC/files/02"),
    ("GET", "/api/projects/BANK-A/client-template"),               # 六期 A168 客户模板（对外格式）
    ("POST", "/api/projects/BANK-A/client-template"),
    ("DELETE", "/api/projects/BANK-A/client-template"),
    ("PUT", "/api/projects/BANK-A/client-template/format"),        # issue 1372 对外格式字段
    ("GET", "/api/projects/BANK-A/templates/updates"),              # A213 有新版角标与按新版重套
    ("POST", "/api/projects/BANK-A/templates/rebase"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/client-acks"),
    ("POST", "/api/projects/BANK-A/deliverables/D4/client-acks"),
    ("POST", "/api/projects/BANK-A/retro/preview"),
    ("POST", "/api/projects/BANK-A/retro/submit"),
    ("POST", "/api/projects/BANK-A/retro/skip"),
    ("POST", "/api/projects/BANK-A/closeout/acceptance"),
    ("POST", "/api/projects/BANK-A/closeout/revisit"),
    ("GET", "/api/projects/BANK-A/retro/answers"),              # #1339 复盘三问、后续机会、归档包
    ("PUT", "/api/projects/BANK-A/retro/answers"),
    ("PUT", "/api/projects/BANK-A/retro/team"),
    ("GET", "/api/projects/BANK-A/closeout/opportunities"),
    ("POST", "/api/projects/BANK-A/closeout/opportunities"),
    ("POST", "/api/projects/BANK-A/closeout/opportunities/1/handover"),
    ("DELETE", "/api/projects/BANK-A/closeout/opportunities/1"),
    ("GET", "/api/projects/BANK-A/closeout/archive"),
    ("POST", "/api/projects/BANK-A/closeout/archive"),
    ("GET", "/api/projects/BANK-A/closeout/archive/1/download"),
    ("GET", "/api/projects/BANK-A/voice"),                     # 六期 A223 项目口径
    ("POST", "/api/projects/BANK-A/voice"),
    ("PUT", "/api/projects/BANK-A/voice/1"),
    ("DELETE", "/api/projects/BANK-A/voice/1"),
    ("GET", "/api/projects/BANK-A/deliverables/D4/voice-check"),
    ("GET", "/api/projects/BANK-A/acceptance-check"),          # 六期 A119
    ("GET", "/api/projects/BANK-A/acceptance-check/export"),
    ("GET", "/api/projects/BANK-A/disposal"),                  # 六期 A120
    ("POST", "/api/projects/BANK-A/disposal/confirm"),
    ("GET", "/api/projects/BANK-A/disposal/export"),
    ("GET", "/api/projects/BANK-A/client-files"),
    ("POST", "/api/projects/BANK-A/client-files/weekly/import"),
    ("POST", "/api/projects/BANK-A/import"),                              # 六期 A210 统一导入
    ("POST", "/api/projects/BANK-A/import/0123456789abcdef/apply"),
    ("GET", "/api/deletions"),
    ("GET", "/api/deletions/export"),
    ("GET", "/api/deletions/1/certificate"),
    ("GET", "/api/deletions/1/certificate/exports"),
    ("GET", "/api/deletions/1"),
    ("POST", "/api/deletions/1/confirm"),
    ("POST", "/api/deletions/1/signed"),
    ("POST", "/api/deletions/1/cancel"),
    ("GET", "/api/projects/BANK-A/deletions"),
    ("POST", "/api/projects/BANK-A/deletions"),
    ("GET", "/api/projects/BANK-A/deletions/closing"),
    ("POST", "/api/projects/BANK-A/deletions/closing"),
    ("PUT", "/api/projects/BANK-A/flowback"),
    ("GET", "/api/admin/roles"),
    ("GET", "/api/admin/users"),
    ("PUT", "/api/admin/users/x/roles"),
    ("POST", "/api/admin/users/x/disable"),
    ("POST", "/api/admin/users/x/enable"),
    ("POST", "/api/admin/users/x/unlock"),
    ("POST", "/api/admin/users"),
    ("POST", "/api/admin/users/x/reset-password"),
    ("POST", "/api/admin/users/x/reset-totp"),
    ("POST", "/api/auth/password"),
    ("PUT", "/api/auth/prefs"),                                     # 六期 C3 个人设置
    ("GET", "/api/users/lookup"),
    ("GET", "/api/admin/jobs"),
    ("GET", "/api/admin/alerts"),               # 六期 G12 运行状况：正在触发的告警
    ("GET", "/api/admin/status-trend"),         # 六期 A192 运行状况：计数与小趋势
    ("GET", "/api/version"),                    # 六期 G12 版本自证
    ("POST", "/api/admin/jobs/selfcheck"),
    ("POST", "/api/admin/jobs/1/retry"),
    ("GET", "/api/admin/storage"),                                  # #1152 D39 模板文件存储与备份
    ("POST", "/api/kb/intake"),
    ("GET", "/api/kb/sources"),
    ("POST", "/api/kb/sources"),
    ("PATCH", "/api/kb/sources/BANK-A"),
    ("POST", "/api/kb/sources/BANK-A/status"),
    ("GET", "/api/kb/sources/BANK-A/events"),
    ("GET", "/api/kb/sources/confirm-queue"),
    ("POST", "/api/kb/sources/confirm-queue/decide"),
    ("GET", "/api/kb/sources/manual-queue"),
    ("POST", "/api/kb/sources/manual-queue/1/upload"),
    ("GET", "/api/kb/sources/returns"),
    ("GET", "/api/kb/sources/summary"),
    ("GET", "/api/kb/sources/returns/weekly"),
    ("POST", "/api/kb/sources/returns"),
    ("GET", "/api/kb/sources/dispatch"),
    ("GET", "/api/kb/sources/packs"),
    ("GET", "/api/kb/sources/packs/PK-0001"),                      # #1907 AC-kact-15 下发包详情
    ("GET", "/api/kb/sources/alarms"),
    ("POST", "/api/kb/sources/alarms/1/resolve"),
    ("GET", "/api/kb/intake"),
    ("GET", "/api/kb/intake/wanted"),
    ("GET", "/api/kb/intake/routed"),           # #1869 我投的去向行
    ("DELETE", "/api/kb/intake/1"),
    ("GET", "/api/kb/intake/1"),
    ("GET", "/api/kb/intake/1/deid"),
    ("POST", "/api/kb/intake/1/deid/rerun"),
    ("POST", "/api/kb/intake/1/deid/decision"),
    ("GET", "/api/kb/deid/weekly"),
    ("POST", "/api/kb/intake/1/source-fields"),
    ("GET", "/api/kb/items"),
    ("POST", "/api/kb/items"),
    ("GET", "/api/kb/items/x"),
    ("GET", "/api/kb/items/x/usage"),
    ("POST", "/api/kb/items/x/versions"),
    ("POST", "/api/kb/items/x/retire"),
    ("POST", "/api/kb/items/x/reconfirm"),
    ("GET", "/api/kb/versions/1"),
    ("PATCH", "/api/kb/versions/1"),
    ("POST", "/api/kb/versions/1/submit"),
    ("POST", "/api/kb/versions/1/review"),
    ("GET", "/api/kb/review-queue"),
    ("GET", "/api/kb/recheck-queue"),
    ("GET", "/api/kb/samples"),
    ("GET", "/api/kb/ingest/exceptions"),
    ("POST", "/api/kb/ingest/exceptions/retry"),
    ("POST", "/api/kb/ingest/exceptions/1/resolve"),
    ("POST", "/api/kb/ingest/exceptions/batch"),
    ("POST", "/api/kb/versions/1/sample"),
    ("POST", "/api/kb/versions/agree-agent"),      # 六期 #2227 批量同意 Agent 意见
    ("GET", "/api/kb/search"),
    ("GET", "/api/kb/basis"),
    ("GET", "/api/kb/meta"),
    ("GET", "/api/kb/versions"),
    ("GET", "/api/kb/stats"),
    ("GET", "/api/kb/panorama"),                # 六期 A141 知识全景
    ("GET", "/api/kb/panorama/domains/GOV"),
    ("GET", "/api/kb/panorama/controls/SOC.ORG.01"),
    ("GET", "/api/kb/panorama/find?q=SOC"),
    ("GET", "/api/kb/panorama/items/KB-NOPE/relations"),   # 六期 O9 条目关系
    ("POST", "/api/kb/panorama/items/KB-NOPE/relations"),  # #1695 建立条目关系（知识管理员）
    ("GET", "/api/kb/products/SOC"),             # 六期 #1751 产品页
    ("GET", "/api/kb/products"),                 # #2620 产品目录
    ("GET", "/api/search?q=SOC"),   # 六期 #1432 全局搜索
    ("GET", "/api/kb/archive/candidates"),       # 六期 B80
    ("GET", "/api/kb/archive"),
    ("POST", "/api/kb/archive"),
    ("POST", "/api/kb/archive/KB-000001/restore"),
    ("GET", "/api/kb/batches"),
    ("GET", "/api/kb/batches/sources"),
    ("GET", "/api/kb/batches/screen"),             # 六期 6.5 初筛例外小表
    ("POST", "/api/kb/batches"),
    ("POST", "/api/kb/batches/1/rollback"),        # 六期 #1689 回滚批次
    ("POST", "/api/kb/batches/1/rollback/undo"),
    ("GET", "/api/kb/health/overview"),        # 六期 B70
    ("GET", "/api/kb/health/cell?product=SOC&domain=GOV"),
    ("GET", "/api/kb/health/discovery"),       # 六期 B72
    ("POST", "/api/kb/health/discovery/proposals/1"),
    ("POST", "/api/kb/health/discovery/changes/1/approve"),
    ("GET", "/api/kb/health/link-pool"),       # 六期 B64
    ("GET", "/api/kb/gaps/board"),             # 六期 A138 缺口与补齐
    ("POST", "/api/kb/gaps/1/define"),         # 六期 #1689 需求定义
    ("GET", "/api/kb/gaps/assignees"),         # 六期 #1689 批量转派可选的人
    ("POST", "/api/kb/gaps/batch"),            # 六期 #1689 批量转派 / 退回
    ("POST", "/api/kb/items/batch"),           # 六期 #1704 条目批量确认 / 退回 / 归档 / 转派
    ("GET", "/api/kb/gaps/purchase"),          # #1234 K2 决定采购
    ("POST", "/api/kb/health/link-pool/cards/1"),
    ("POST", "/api/kb/health/link-pool/items/1"),   # #911
    ("POST", "/api/kb/health/link-pool/checks/SOC.X.p1"),   # #1238：知识管理员核对本体变更
    ("GET", "/api/kb/signoff"),                # #857 槽位认可、统一域复核
    ("POST", "/api/kb/signoff/cards/1"),
    ("POST", "/api/kb/signoff/domains"),
    ("GET", "/api/kb/health/calibration"),     # 六期 B73
    ("POST", "/api/kb/health/calibration/1"),
    ("GET", "/api/kb/health/trial"),           # 六期 B57
    ("POST", "/api/kb/health/trial/1"),
    ("GET", "/api/kb/health/golden"),           # 六期 B61
    ("GET", "/api/kb/backfill"),                # 六期 B85 专家认可后补清单
    ("GET", "/api/kb/baseline-review"),         # 六期 C8 产品基线差异审阅卡
    ("POST", "/api/kb/baseline-review/1"),
    ("POST", "/api/kb/health/golden/1"),
    ("GET", "/api/kb/health/revision-monthly"),  # 六期 B51
    ("GET", "/api/kb/health/month-plan"),       # 六期 B50
    ("POST", "/api/kb/health/month-plan/priority"),
    ("GET", "/api/kb/health/month-plan/outcome"),
    ("GET", "/api/projects/BANK-A/kb-feedback"),
    ("POST", "/api/projects/BANK-A/kb-feedback"),
]


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def _login_ok(client, user):
    r = login(client, *user)
    assert r.status_code == 200, r.text
    return r.json()["csrf_token"]


@pytest.mark.parametrize(("method", "path"), PROTECTED)
def test_protected_endpoints_require_login(client, method, path):
    assert client.request(method, path, json={}).status_code == 401


def test_every_api_route_is_protected_or_public(client):
    """防止新增接口漏掉：除白名单外，所有 /api 路由都必须出现在 PROTECTED 里。"""
    from app.core.auth import PUBLIC_PATHS

    from .routes import all_routes

    listed = {p.split("?")[0] for _, p in PROTECTED}
    for path, _methods in all_routes(app):   # 不能直接遍历 app.routes（#1124 W-01：新版 FastAPI 下一条都取不到）
        if path.startswith("/api") and path not in PUBLIC_PATHS:
            # 路径参数（{code}、{dcode}、{qid}……）匹配任意一段，PROTECTED 里写具体值即可
            pattern = re.compile("^" + re.sub(r"\\{[^}]+\\}", "[^/]+", re.escape(path)) + "$")
            assert any(pattern.match(p) for p in listed), f"{path} 没有列入 PROTECTED，请补测试"


def test_public_endpoints(client):
    assert client.get("/api/health").status_code == 200
    assert client.post("/api/auth/login", json={"username": "x", "password": "y", "totp": "000000"}).status_code == 401


def test_login_sets_hardened_cookie(client, make_user):
    r = login(client, *make_user())
    assert r.status_code == 200
    cookie = r.headers["set-cookie"]
    assert f"{sessions.COOKIE_NAME}=" in cookie
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie or "SameSite=Strict" in cookie
    assert r.json()["csrf_token"]
    assert client.get("/api/auth/me").status_code == 200


def test_wrong_password_and_wrong_totp_rejected(client, make_user):
    name, pw, secret = make_user()
    assert client.post("/api/auth/login", json={"username": name, "password": pw + "x",
                                                "totp": totp_code(secret)}).status_code == 401
    assert client.post("/api/auth/login", json={"username": name, "password": pw, "totp": "123456"}).status_code == 401
    assert client.get("/api/projects").status_code == 401


def test_totp_code_cannot_be_reused(client, make_user):
    user = make_user()
    code = totp_code(user[2])
    body = {"username": user[0], "password": user[1], "totp": code}
    assert client.post("/api/auth/login", json=body).status_code == 200
    client.cookies.clear()
    assert client.post("/api/auth/login", json=body).status_code == 401


def test_lockout_after_repeated_failures(client, make_user):
    name, pw, secret = make_user()
    for _ in range(5):
        client.post("/api/auth/login", json={"username": name, "password": "Wrong-pass-1", "totp": "000000"})
    r = login(client, name, pw, secret)
    assert r.status_code == 401
    assert "锁定" in r.json()["detail"]


# ---- 试用机免动态码（决策记录 2026-12-03）：只在非生产生效，开关关闭时行为不变 ----


@pytest.fixture
def totp_off(monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "login_totp_disabled", True)


def _login_audits(name: str) -> list[AuditLog]:
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.action == "auth.login", AuditLog.actor == name)))


def test_totp_still_required_when_switch_off(client, make_user):
    name, pw, _ = make_user()
    assert client.post("/api/auth/login", json={"username": name, "password": pw}).status_code == 422
    assert client.post("/api/auth/login", json={"username": name, "password": pw, "totp": "123456"}).status_code == 401
    assert client.get("/api/health").json()["login_totp_disabled"] is False


def test_totp_skipped_when_switch_on(client, make_user, totp_off):
    name, pw, _ = make_user()
    assert client.get("/api/health").json()["login_totp_disabled"] is True
    r = client.post("/api/auth/login", json={"username": name, "password": pw})
    assert r.status_code == 200 and r.json()["csrf_token"]
    assert client.get("/api/auth/me").status_code == 200
    allowed = [a for a in _login_audits(name) if a.result == "allowed"]
    assert len(allowed) == 1 and "totp_skipped" in allowed[0].detail and pw not in allowed[0].detail


def test_totp_off_wrong_password_rejected_and_locks(client, make_user, totp_off):
    name, pw, _ = make_user()
    for _ in range(5):
        assert client.post("/api/auth/login", json={"username": name, "password": "Wrong-pass-1"}).status_code == 401
    r = client.post("/api/auth/login", json={"username": name, "password": pw})
    assert r.status_code == 401 and "锁定" in r.json()["detail"]
    assert all("totp_skipped" not in a.detail for a in _login_audits(name))


def test_session_id_rotates_on_login(client, make_user):
    user = make_user()
    _login_ok(client, user)
    old = client.cookies.get(sessions.COOKIE_NAME)
    r = login(client, *user, step_offset=1)
    assert r.status_code == 200
    new = client.cookies.get(sessions.COOKIE_NAME)
    assert new and new != old
    assert sessions.load(old) is None  # 旧会话已作废


def test_unsafe_requests_need_csrf_token(client, make_user):
    csrf = _login_ok(client, make_user())
    assert client.post("/api/auth/logout").status_code == 403
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": "forged"}).status_code == 403
    assert client.get("/api/auth/me").status_code == 200  # 被拒绝的请求没有生效
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 204


def test_non_ascii_csrf_header_is_403_not_500(make_user):
    """#1124 白盒渗透 W-03：CSRF 头带非 ASCII 字节时 compare_digest 抛 TypeError，曾返回 500。"""
    with TestClient(app, raise_server_exceptions=False) as c:
        _login_ok(c, make_user())
        r = c.post("/api/auth/logout", headers={"X-CSRF-Token": "été".encode("latin-1")})
        assert r.status_code == 403
        assert c.get("/api/auth/me").status_code == 200


def test_non_ascii_digit_totp_is_401_not_500(make_user):
    """#1124 白盒渗透 W-04：动态码填全角以外的其他 Unicode 数字（如阿拉伯-印度数字）时 isdigit 为真，
    compare_digest 抛 TypeError，登录接口曾返回 500。"""
    name, password, _secret = make_user()
    with TestClient(app, raise_server_exceptions=False) as c:
        r = c.post("/api/auth/login", json={"username": name, "password": password,
                                            "totp": "١٢٣٤٥٦"})
        assert r.status_code == 401


def test_every_unsafe_route_requires_csrf(make_user):
    """#1124 白盒渗透：逐个方法核对，所有修改类接口登录后不带 CSRF 令牌一律 403（不只抽查 logout）。"""
    from .routes import all_routes

    with TestClient(app, raise_server_exceptions=False) as c:
        _login_ok(c, make_user())
        missing = []
        for path, methods in all_routes(app):
            if not path.startswith("/api") or path in PUBLIC_PATHS_FOR_CSRF:
                continue
            url = re.sub(r"\{[^}]+\}", "1", path)
            for m in sorted(methods & {"POST", "PUT", "PATCH", "DELETE"}):
                if c.request(m, url, json={}).status_code != 403:
                    missing.append(f"{m} {path}")
        assert not missing, missing
        assert c.get("/api/auth/me").status_code == 200   # 上面全被拒，会话还在


def test_me_returns_csrf_for_page_reload(client, make_user):
    name, *_ = user = make_user()
    csrf = _login_ok(client, user)
    me = client.get("/api/auth/me").json()
    assert me["username"] == name and me["csrf_token"] == csrf


def test_logout_invalidates_session(client, make_user):
    csrf = _login_ok(client, make_user())
    token = client.cookies.get(sessions.COOKIE_NAME)
    assert client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 204
    assert sessions.load(token) is None
    client.cookies.set(sessions.COOKIE_NAME, token)  # 拿旧 Cookie 重放也不行
    assert client.get("/api/projects").status_code == 401


def test_idle_timeout(client, make_user, monkeypatch):
    _login_ok(client, make_user())
    t0 = sessions.now()
    monkeypatch.setattr(sessions, "now", lambda: t0 + 29 * 60)
    assert client.get("/api/auth/me").status_code == 200         # 29 分钟内有操作，续期
    monkeypatch.setattr(sessions, "now", lambda: t0 + 29 * 60 + 31 * 60)
    assert client.get("/api/auth/me").status_code == 401         # 之后 31 分钟无操作，超时


def test_absolute_lifetime(client, make_user, monkeypatch):
    _login_ok(client, make_user())
    t0 = sessions.now()
    for minutes in range(20, 12 * 60, 20):  # 一直有操作
        monkeypatch.setattr(sessions, "now", lambda m=minutes: t0 + m * 60)
        assert client.get("/api/auth/me").status_code == 200
    monkeypatch.setattr(sessions, "now", lambda: t0 + 12 * 3600 + 60)
    assert client.get("/api/projects").status_code == 401


def test_disabled_user_loses_access(client, make_user):
    name, *_ = user = make_user()
    _login_ok(client, user)
    with SessionLocal() as db:
        db.scalar(select(User).where(User.username == name)).is_active = False
        db.commit()
    assert client.get("/api/projects").status_code == 401


def test_audit_never_contains_passwords(client, make_user):
    name, pw, secret = make_user()
    client.post("/api/auth/login", json={"username": name, "password": pw + "x", "totp": "000000"})
    client.post("/api/auth/login", json={"username": pw, "password": pw, "totp": "000000"})  # 口令误填进用户名
    login(client, name, pw, secret)
    with SessionLocal() as db:
        details = [(a.actor, a.detail) for a in db.scalars(select(AuditLog).where(AuditLog.action == "auth.login"))]
    assert details and all(pw not in actor and pw not in detail for actor, detail in details)


def test_password_policy():
    with pytest.raises(PasswordPolicyError):
        check_password_policy("short1A!", 12)
    with pytest.raises(PasswordPolicyError):
        check_password_policy("alllowercaseletters", 12)
    check_password_policy("Long-enough-pass1", 12)


# ---- 启动检查与初始账号 ----

def _settings(**kw) -> Settings:
    base = {"app_env": "prod", "seed_demo_data": False, "session_backend": "redis", "cookie_secure": True,
            "test_account_username": "", "test_account_password": "", "test_account_totp_secret": "",
            "bootstrap_admin_username": "", "bootstrap_admin_password": "", "bootstrap_admin_totp_secret": "",
            "minio_endpoint": "minio:9000", "minio_access_key": "k", "minio_secret_key": "x" * 24,
            "minio_root_user": "root",
            "totp_keys": "p1:" + "A" * 43 + "=",
            "database_url": "postgresql+psycopg://consult:p@postgres:5432/consult",
            "kb_database_url": "postgresql+psycopg://consult_kb:q@postgres:5432/consult_kb"}
    return Settings(_env_file=None, **{**base, **kw})


def test_prod_refuses_test_account():
    with pytest.raises(BootstrapError):
        check_settings(_settings(test_account_username="t", test_account_password="x"))


def test_prod_refuses_memory_sessions_and_insecure_cookie():
    with pytest.raises(BootstrapError):
        check_settings(_settings(session_backend="memory"))
    with pytest.raises(BootstrapError):
        check_settings(_settings(cookie_secure=False))
    check_settings(_settings())


def test_prod_requires_separate_kb_database_and_account():
    with pytest.raises(BootstrapError, match="知识区"):
        check_settings(_settings(kb_database_url=""))
    with pytest.raises(BootstrapError, match="账号"):   # 同一个账号
        check_settings(_settings(kb_database_url="postgresql+psycopg://consult:p@postgres:5432/consult_kb"))
    with pytest.raises(BootstrapError, match="账号"):   # 同一个库
        check_settings(_settings(kb_database_url="postgresql+psycopg://consult_kb:q@postgres:5432/consult"))
    check_settings(_settings(app_env="test", kb_database_url=""))   # 测试机可以不分库


def test_no_default_accounts_without_config(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.core.migrate import upgrade_to_head

    eng = create_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    upgrade_to_head(eng)
    with sessionmaker(bind=eng)() as db:
        ensure_initial_users(db, _settings(app_env="dev"))
        assert db.scalar(select(User.id)) is None
    eng.dispose()


def test_bootstrap_admin_created_once(tmp_path):
    from sqlalchemy import create_engine, func
    from sqlalchemy.orm import sessionmaker

    from app.core.migrate import upgrade_to_head
    from app.core.security import new_totp_secret

    eng = create_engine(f"sqlite:///{tmp_path / 'boot.db'}")
    upgrade_to_head(eng)
    s = _settings(bootstrap_admin_username="admin1", bootstrap_admin_password="Boot-strap-pass1",
                  bootstrap_admin_totp_secret=new_totp_secret())
    with sessionmaker(bind=eng)() as db:
        ensure_initial_users(db, s)
        ensure_initial_users(db, s)
        assert db.scalar(select(func.count(User.id))) == 1
        # 已有用户后，.env 里删掉口令也不报错
        ensure_initial_users(db, _settings(bootstrap_admin_username="admin1"))
    eng.dispose()


def test_bootstrap_admin_rejects_weak_password(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from app.core.migrate import upgrade_to_head
    from app.core.security import new_totp_secret

    eng = create_engine(f"sqlite:///{tmp_path / 'weak.db'}")
    upgrade_to_head(eng)
    s = _settings(bootstrap_admin_username="admin1", bootstrap_admin_password="admin",
                  bootstrap_admin_totp_secret=new_totp_secret())
    with sessionmaker(bind=eng)() as db, pytest.raises(BootstrapError):
        ensure_initial_users(db, s)
    eng.dispose()


def test_test_account_exists_in_test_env():
    with SessionLocal() as db:
        assert db.scalar(select(User).where(User.username == TEST_USER)) is not None
    assert TEST_PASSWORD  # 由 conftest 随机生成
