"""权限矩阵：角色 × 接口逐格断言，以及三权分立、项目成员管理的规则。

改动 app/core/permissions.py 或任何接口的权限时，必须同步更新这里。
"""
import secrets

import pytest
from sqlalchemy import select

from app.cli import main as cli_main
from app.core import sessions
from app.core.db import SessionLocal
from app.core.permissions import CONSULTANT, RoleRuleError, roles_of, set_roles
from app.main import app
from app.models import AuditLog, Project, ProjectMember, User

from .conftest import create_user, logged_in_client

# 账号类型 → (系统角色, 项目成员身份)
ACTORS = {
    "member":    ((CONSULTANT,), {"BANK-A": "manager"}),   # BANK-A 的项目经理
    "outsider":  ((CONSULTANT,), {"MFG-C": "member"}),     # 顾问，但不是 BANK-A 成员
    "sys_admin": (("sys_admin",), {}),
    "auditor":   (("security_auditor",), {}),
    "no_role":   ((), {}),
}
COLUMNS = list(ACTORS)

OUTLINE = {"titles": ["权限矩阵：现状", "权限矩阵：差距"]}
SECTION = {"body": "权限矩阵测试正文：值班台交接记录为纸质 [O-01]。"}
NOTE = {"kind": "observation", "title": "权限矩阵：值班室巡查", "content": "值班台有两块大屏，交接班记录为纸质。"}
# (方法, 路径, 请求体) → 每类账号的期望状态码，顺序同 COLUMNS
MATRIX = [
    (("GET", "/api/auth/me", None),                     (200, 200, 200, 200, 200)),
    (("GET", "/api/projects", None),                    (200, 200, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A", None),             (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B", None),             (404, 404, 403, 403, 403)),
    # 项目全景（四期 A25①）：项目成员可看，非成员 404
    (("GET", "/api/projects/BANK-A/panorama", None),    (200, 404, 403, 403, 403)),
    # 节点状态（六期 issue 1498）：同项目可见性，成员 200、非成员 404
    (("GET", "/api/projects/BANK-A/node-states", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/node-states", None), (404, 404, 403, 403, 403)),
    # Agent 运行情况（四期 A29）：全景多出“Agent 运行”行，成员可看，非成员 404；
    # Agent 运行记录接口（/api/agent-activity/*）六期 #910 清单 5 已删除，一律 404
    (("GET", "/api/projects/BANK-A/panorama?runs=1", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/panorama?runs=1", None), (404, 404, 403, 403, 403)),
    # 驾驶舱首屏聚合（六期 A183 续）：同项目可见性，成员 200、非成员 404
    (("GET", "/api/projects/BANK-A/cockpit", None),     (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/cockpit", None),     (404, 404, 403, 403, 403)),
    # 动态时间线（六期 A197）：同项目可见性，成员 200、非成员 404
    (("GET", "/api/projects/BANK-A/timeline", None),    (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/timeline?deliverable=D1", None), (404, 404, 403, 403, 403)),
    # 正在编辑在线状态（六期 #1859）：同项目可见性，成员 200、非成员 404
    (("GET", "/api/projects/BANK-A/presence?kind=deliverable&obj=D3", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/presence", {"kind": "deliverable", "obj": "D3", "section": "s1"}), (200, 404, 403, 403, 403)),
    (("DELETE", "/api/projects/BANK-A/presence?kind=deliverable&obj=D3&section=s1", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/presence?kind=deliverable&obj=D3", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/agent-activity/knowledge", None),    (404, 404, 404, 404, 404)),
    (("POST", "/api/agent-activity/knowledge/jobs/999999/retry", None), (404, 404, 404, 404, 404)),
    (("GET", "/api/agent-activity/projects", None),     (404, 404, 404, 404, 404)),
    # 项目总览（方案 A）：只给咨询业务负责人；顾问 403（负责人 200 在 test_portfolio 里测）
    (("GET", "/api/portfolio", None),                   (403, 403, 403, 403, 403)),
    (("GET", "/api/portfolio/team-load", None),         (403, 403, 403, 403, 403)),   # 六期 #1152 D36 团队负载同样只给负责人
    (("GET", "/api/practice", None),                    (200, 200, 403, 403, 403)),   # 六期 #1251 练习项目：业务角色各看自己的
    # 指标看板（三期 F2）：只给咨询业务负责人（负责人 200 在 test_indicators 里测）
    (("GET", "/api/indicators", None),                  (403, 403, 403, 403, 403)),
    (("GET", "/api/indicators/quarter", None),          (403, 403, 403, 403, 403)),   # 六期 A175 季度评审
    (("POST", "/api/indicators/quarter/archive", None), (403, 403, 403, 403, 403)),
    # AI 质量事件台账（四期 F3）：台账只给咨询业务负责人；登记挂 BANK-A 须是成员（非成员 404）；
    # 他人事件详情和处置 404（负责人、项目经理、登记人在 test_quality_incidents 里测）
    (("GET", "/api/quality-incidents", None),           (403, 403, 403, 403, 403)),
    # 四期 B42 投毒处置：只给知识管理员、咨询业务负责人（报告另含知识专家），顾问和非业务角色一律 403
    (("GET", "/api/kb/poison", None),                   (403, 403, 403, 403, 403)),
    (("GET", "/api/kb/poison/999999", None),            (403, 403, 403, 403, 403)),
    (("POST", "/api/kb/poison/report", {"doc_id": "GOV-0001", "note": "x"}), (403, 403, 403, 403, 403)),
    # 五期 B45 缺口萃取题、征集卡：业务角色可调，只有被派的人能转（其他人 404），非业务角色 403
    (("POST", "/api/kb/gaps/999999/pass", None),         (404, 404, 403, 403, 403)),
    (("POST", "/api/kb/poison/999999/propose", {"decision": "clear"}), (403, 403, 403, 403, 403)),
    (("POST", "/api/kb/poison/999999/decide", {"approve": True}), (403, 403, 403, 403, 403)),
    (("POST", "/api/kb/poison/999999/notice", {"action": "dismiss"}), (403, 403, 403, 403, 403)),
    (("POST", "/api/kb/poison/versions/999999/corroborate", None), (403, 403, 403, 403, 403)),
    (("POST", "/api/quality-incidents", {"category": "bogus", "ref_kind": "run", "ref_id": "1", "project": "BANK-A"}),
     (422, 422, 403, 403, 403)),
    # 白盒 W-07（#1309）：登记时核对关联对象归属——挂别的项目（GRID-B）的交付件、本项目没有的交付件、
    # 不挂项目却挂交付件、不存在的知识条目，一律 404（与权限隔离一致，不泄露对象是否存在）
    (("POST", "/api/quality-incidents", {"category": "repealed_basis", "ref_kind": "deliverable", "ref_id": "D7",
                                         "project": "GRID-B"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/quality-incidents", {"category": "repealed_basis", "ref_kind": "deliverable", "ref_id": "D99",
                                         "project": "BANK-A"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/quality-incidents", {"category": "repealed_basis", "ref_kind": "deliverable", "ref_id": "D7",
                                         "project": ""}), (404, 404, 403, 403, 403)),
    (("POST", "/api/quality-incidents", {"category": "repealed_basis", "ref_kind": "kb_item",
                                         "ref_id": "KB-NOPE-0001", "project": ""}), (404, 404, 403, 403, 403)),
    (("GET", "/api/quality-incidents/999999", None),    (404, 404, 403, 403, 403)),
    (("POST", "/api/quality-incidents/999999/events", {"step": "assess"}), (404, 404, 403, 403, 403)),
    # Agent md 版本库与撤销回滚（四期 F3②e）：咨询业务负责人、系统管理员（负责人 200 在 test_agent_md_rollback 里测）
    (("GET", "/api/agent-md/report-writer/versions", None), (403, 403, 200, 403, 403)),
    (("GET", "/api/agent-md/report-writer/versions/000000000000", None), (403, 403, 404, 403, 403)),
    (("POST", "/api/agent-md/report-writer/unpin", {"reason": "权限矩阵"}), (403, 403, 404, 403, 403)),
    # 我的任务（三期 B17②）：业务角色可用；退回不在本人待办里的对象 404，无业务角色 403
    # 六期 #922：系统管理员也能看我的任务（只有“网关排队”卡），退回、全组、取舍仍 403
    (("GET", "/api/my-tasks", None),                    (200, 200, 200, 403, 403)),
    # 六期 #1767 代理期（总成 F.7）：业务角色可设；代理人须同项目成员（matrix_target 不是任何项目成员 → 422）
    (("GET", "/api/me/proxy", None),                    (200, 200, 403, 403, 403)),
    (("PUT", "/api/me/proxy", {"proxy": "matrix_target", "start": "2026-01-01", "end": "2099-01-01"}),
                                                        (422, 422, 403, 403, 403)),
    (("DELETE", "/api/me/proxy", None),                 (200, 200, 403, 403, 403)),
    # 六期 A198 通知中心：与我的任务同口径（业务角色、系统管理员）
    (("GET", "/api/notifications", None),               (200, 200, 200, 403, 403)),
    (("POST", "/api/notifications/read", {}),           (200, 200, 200, 403, 403)),
    # 我的任务“全组”（五期 A64③）：只给知识专家 / 知识管理员（200 在 test_my_tasks_group 里测）
    (("GET", "/api/my-tasks/group", None),              (403, 403, 403, 403, 403)),
    # 二轮渗透 R2-01：定位卡在谁那里只给业务角色；系统管理员、审计员、无角色 403（三权分立，不看知识侧待办标题）
    (("GET", "/api/my-tasks/locate?kind=kb_gap&ref_id=1", None), (200, 200, 403, 403, 403)),
    # 白盒 W-06（#1218）：本周客户会只给业务角色；系统管理员、审计员 403（三权分立）
    (("GET", "/api/my-tasks/meetings", None),           (200, 200, 403, 403, 403)),
    (("POST", "/api/my-tasks/return", {"kind": "confirmation", "ref_id": 999999, "reason": "依据不对"}),
                                                        (404, 404, 403, 403, 403)),
    # #791 排不上需取舍：只给咨询业务负责人（200、404 在 test_capacity_trade 里测）
    (("POST", "/api/my-tasks/trade", {"expert_id": 999999, "choice": "delay"}),
                                                        (403, 403, 403, 403, 403)),
    # 专家工作台（四期 B23①②）：只给知识专家（200 在 test_expert_bench 里测），矩阵里的角色全部 403
    (("GET", "/api/expert-bench/cards", None),          (403, 403, 403, 403, 403)),
    (("POST", "/api/expert-bench/cards/999999/answer", {"answers": [{"id": "keep", "choice": "yes"}]}),
                                                        (403, 403, 403, 403, 403)),
    (("POST", "/api/expert-bench/deid-preview", {"texts": {"how": "示范"}}),
                                                        (403, 403, 403, 403, 403)),
    # 四期 B44：对照审核、修改后认可、分组成批认可、专家档案，同样只给知识专家（200 在 test_kb_expert_ux 里测）
    (("GET", "/api/expert-bench/compare/999999", None), (403, 403, 403, 403, 403)),
    (("POST", "/api/expert-bench/cards/999999/revise", {"body": "## 做法\n\n示范"}),
                                                        (403, 403, 403, 403, 403)),
    (("GET", "/api/expert-bench/groups", None),         (403, 403, 403, 403, 403)),
    (("POST", "/api/expert-bench/batch-approve", {"version_ids": [999999]}),
                                                        (403, 403, 403, 403, 403)),
    (("GET", "/api/expert-bench/profile", None),        (403, 403, 403, 403, 403)),
    (("PUT", "/api/expert-bench/profile", {"products": ["SOC"], "industries": []}),
                                                        (403, 403, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/members", None),     (200, 404, 403, 403, 403)),
    # 六期 A225：每人作业汇总，成员可看（不在本项目的人 404）、非成员 404（200 在 test_member_events_a225 里测）
    (("GET", "/api/projects/BANK-A/members/nobody-a225/work", None), (404, 404, 403, 403, 403)),
    # 六期 A167：按字段可改矩阵，成员可看、非成员 404；立项后只读的字段项目经理改也 409（经变更登记）
    (("GET", "/api/projects/BANK-A/field-matrix", None), (200, 404, 403, 403, 403)),
    (("PATCH", "/api/projects/BANK-A", {"tier": "strict"}), (409, 404, 403, 403, 403)),
    # 六期 A167：客户关键人成员可看；member 是 BANK-A 项目经理，空姓名 422（不改 BANK-A）；非成员 404
    (("GET", "/api/projects/BANK-A/key-persons", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/key-persons", {"name": " "}), (422, 404, 403, 403, 403)),
    (("PATCH", "/api/projects/BANK-A/key-persons/999999", {"role": "x"}), (404, 404, 403, 403, 403)),
    # #1237 G2：客户要求台账成员可看、项目经理登记与落实；改严格档、访问记录摘要只给项目经理；非成员 404
    (("GET", "/api/projects/BANK-A/client-requests", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/client-requests", {"kind": "bad", "ref": "x", "received_at": "2026-12-01T00:00:00+08:00"}), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/client-requests/999999/done", {"done_ref": "x"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/tier", {"tier": "strict", "ref": "x"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/access-summary", None), (200, 404, 403, 403, 403)),
    # 网页立项（二期 A3）：要咨询业务负责人角色，顾问（含项目经理）403
    (("GET", "/api/catalog/products", None),            (200, 200, 403, 403, 403)),
    (("POST", "/api/projects", {"code": "QA-MTX", "tier": "standard", "product": "SOC", "industry": "其他"}),
                                                        (403, 403, 403, 403, 403)),
    # 验收与保留期（M4 ①）：member 是 BANK-A 项目经理，验收日写在将来 → 422（不改 BANK-A）；非成员 404
    (("POST", "/api/projects/BANK-A/acceptance", {"accepted_on": "2999-01-01"}), (422, 404, 403, 403, 403)),
    # 四期 A31 ⑦⑧：结项清单成员可看；终止要项目经理，空原因 → 422（不改 BANK-A）；非成员 404
    (("GET", "/api/projects/BANK-A/closeout", None),    (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/terminate", {"reason": ""}), (422, 404, 403, 403, 403)),
    # 四期 A42：暂停 / 恢复要项目经理，空原因 422（不改 BANK-A）；签字凭证成员可看可登记；批注导入成员可用；非成员 404
    (("POST", "/api/projects/BANK-A/pause", {"reason": ""}), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/resume", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/sign-proofs", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/sign-proofs", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/client-comments", None), (404, 404, 403, 403, 403)),
    # 六期 A168：公司模板只给知识管理员、咨询业务负责人，项目经理只读；客户模板非成员 404、成员可看
    (("GET", "/api/settings/templates", None), (200, 403, 403, 403, 403)),
    (("POST", "/api/settings/templates/1/approve", None), (403, 403, 403, 403, 403)),
    # 六期 A209：新版候选项目经理只读、其余 403；登记与审只知识管理员、专家认可只知识专家（四角色细测在 test_doc_templates）
    (("GET", "/api/settings/templates/candidates", None), (200, 403, 403, 403, 403)),
    (("POST", "/api/settings/templates/candidates", None), (403, 403, 403, 403, 403)),
    (("POST", "/api/settings/templates/1/review", {"approve": True}), (403, 403, 403, 403, 403)),
    (("POST", "/api/settings/templates/1/expert-ack", None), (403, 403, 403, 403, 403)),
    # 六期 A214：模板库五类文本模板，项目经理只读、登记只知识管理员（四角色细测在 test_template_kinds）
    (("GET", "/api/settings/templates/kinds", None), (200, 403, 403, 403, 403)),
    (("POST", "/api/settings/templates/kinds/notice", {"sections": {}, "note": "x"}), (403, 403, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/client-template", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/client-template", None), (404, 404, 403, 403, 403)),
    # A213：有新版角标成员可看、非成员 404；按新版重套仅本项目项目经理（member 即 BANK-A 项目经理，无可套项 200 不改数据）
    (("GET", "/api/projects/BANK-A/templates/updates", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/templates/rebase", {}), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/templates/rebase", {}), (404, 404, 403, 403, 403)),
    # issue 1372：客户侧安排与对外格式字段，项目成员可看、非成员 404；改动仅本项目项目经理（member 即 BANK-A 项目经理）
    (("GET", "/api/projects/BANK-A/client-schedule", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/client-schedule/limit", {"hours": 4}), (404, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/client-template/format", {"language": "中文"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D4/client-acks", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D4/client-acks", None), (404, 404, 403, 403, 403)),
    # 五期 A22：意见挂原文，成员可看；处理时键不存在 404（不改 BANK-A）；非成员 404
    (("GET", "/api/projects/BANK-A/deliverables/D7/comments", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deliverables/D7/comments/C999999", {"decision": "adopt"}),
     (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/comments/C1", {"decision": "adopt"}), (404, 404, 403, 403, 403)),
    # 四期 A38 结项复盘：项目经理做；空理由 422、未预览就提交 409（都不改 BANK-A）；预览用非成员项目 → 404
    (("POST", "/api/projects/BANK-A/retro/skip", {"reason": ""}), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/retro/submit", {"items": []}), (409, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/retro/preview", None), (404, 404, 403, 403, 403)),
    # 五期 A79：结项逐条对照合同验收标准（项目经理勾选；BANK-A 没有要点卡，任何条目都是 422）
    (("POST", "/api/projects/BANK-A/closeout/acceptance", {"item": "x", "checked": True}), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/closeout/acceptance", {"item": "x", "checked": True}), (404, 404, 403, 403, 403)),
    # #1230：客户回访交付总监或项目经理登记；member 是 BANK-A 项目经理，分数越界 → 422（不改 BANK-A）；非成员 404
    (("POST", "/api/projects/BANK-A/closeout/revisit", {"scores": {"pro": 9}}), (422, 404, 403, 403, 403)),
    # #1339：复盘三问、后续机会、归档包——成员可看；写只给项目经理（member 是 BANK-A 项目经理，非法输入 422 / 不存在 404，
    # 不改 BANK-A）；团队补充项目经理走三问 409；非成员 404
    (("GET", "/api/projects/BANK-A/retro/answers", None), (200, 404, 403, 403, 403)),
    (("PUT", "/api/projects/BANK-A/retro/answers", {"next": "x" * 501}), (422, 404, 403, 403, 403)),
    (("PUT", "/api/projects/BANK-A/retro/team", {"text": "x"}), (409, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/closeout/opportunities", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/closeout/opportunities", {"name": ""}), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/closeout/opportunities/999999/handover", None), (404, 404, 403, 403, 403)),
    (("DELETE", "/api/projects/GRID-B/closeout/opportunities/1", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/closeout/archive", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/closeout/archive", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/closeout/archive/999999/download", None), (404, 404, 403, 403, 403)),
    # 六期 A119：验收对照与验收单导出，成员可用，非成员 404
    (("GET", "/api/projects/BANK-A/acceptance-check", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/acceptance-check/export", None), (404, 404, 403, 403, 403)),
    # 六期 A120：数据处置清单成员可看、确认只给项目经理（代号不对 422），未确认不导出 409；非成员 404
    (("GET", "/api/projects/BANK-A/disposal", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/disposal/confirm", {"delete_confirmed": True, "project_code": "X"}), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/disposal/confirm", {"delete_confirmed": True, "project_code": "GRID-B"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/disposal/export", None), (404, 404, 403, 403, 403)),
    # 六期 D10：对客文件外发登记与离线修改导入，成员可用（没传文件 422），非成员 404
    (("GET", "/api/projects/BANK-A/client-files", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/client-files/weekly/import", None), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/client-files/weekly/import", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/client-files", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/acceptance", {"accepted_on": "2026-01-01"}), (404, 404, 403, 403, 403)),
    # 删除（M4 ②）：确认队列只给咨询业务负责人（矩阵里没有这个角色，负责人的 200 在 test_deletion 里测）；
    # member 是 BANK-A 项目经理：收到日期写在将来 → 422（不在 BANK-A 留下申请）；非成员 404
    # 六期 A166：安全审计员只读队列与详情（不存在的申请 404），确认、撤销仍 403
    (("GET", "/api/deletions", None),                   (403, 403, 403, 200, 403)),
    (("GET", "/api/deletions/999999", None),            (403, 403, 403, 404, 403)),
    # 六期 A151：导出删除记录只给咨询业务负责人（审计员只读列表 /api/audit/deletions，不导出）
    (("GET", "/api/deletions/export", None),            (403, 403, 403, 403, 403)),
    # #1150 D18：项目经理可按项目导出自己项目的删除记录（BANK-A 没有已完成的记录 → 404），非成员 404
    (("GET", "/api/deletions/export?project=BANK-A", None), (404, 404, 403, 403, 403)),
    # #1170：删除确认书导出只给咨询业务负责人；外发登记负责人与审计员只读（不存在的申请 404）
    (("GET", "/api/deletions/999999/certificate", None), (403, 403, 403, 403, 403)),
    (("GET", "/api/deletions/999999/certificate/exports", None), (403, 403, 403, 404, 403)),
    (("POST", "/api/deletions/999999/confirm", {"flowback": "none"}), (403, 403, 403, 403, 403)),
    # #2046：登记客户签收日只给咨询业务负责人，审计员只读 → 403
    (("POST", "/api/deletions/999999/signed", {"signed_on": "2026-12-02"}), (403, 403, 403, 403, 403)),
    (("POST", "/api/deletions/999999/cancel", {"reason": "客户书面撤回"}), (403, 403, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deletions", None),   (200, 404, 403, 403, 403)),
    # 六期 A166：处置节点收尾顺序成员可看；发起只给项目经理，前三步未完成 409
    (("GET", "/api/projects/BANK-A/deletions/closing", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deletions/closing", {"project_code": "BANK-A", "declared": True}),
     (409, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deletions", {"request_ref": "函-1", "received_on": "2999-01-01"}),
     (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deletions", {"request_ref": "函-1", "received_on": "2026-01-01"}),
     (404, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/flowback", {"allowed": False}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/evidences", None),   (200, 404, 403, 403, 403)),
    # 六期 A108 资料清单台账与拖入：成员可看可写，非成员 404；未选文件 422；改状态缺说明 422
    (("GET", "/api/projects/BANK-A/materials", None),   (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/materials", None),   (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/materials/intake", None), (422, 404, 403, 403, 403)),
    (("PUT", "/api/projects/BANK-A/materials/M-01", {"status": "substitute"}), (422, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/materials/M-01", {"status": "offline"}), (404, 404, 403, 403, 403)),
    (("PUT", "/api/projects/BANK-A/materials/M-99/due", {"due_on": None}), (404, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/materials/M-01/due", {"due_on": None}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/materials/chase", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/materials/chases/999999/send", {}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/materials/chases/1/send", {}), (404, 404, 403, 403, 403)),
    # issue 1816：台账行催办成员可做（M-99 不在台账 404），非成员 404；回收完成放行只给项目经理（BANK-A 六条未满足 422），非成员 404
    (("POST", "/api/projects/BANK-A/materials/M-99/nudge", {"channel": "email"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/materials/M-01/nudge", {"channel": "email"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/collect/release", None), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/collect/release", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/notes", NOTE),      (201, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/evidences/O-01", None), (200, 404, 403, 403, 403)),   # 上一行建的第一条观察
    (("POST", "/api/projects/GRID-B/notes", NOTE),      (404, 404, 403, 403, 403)),
    # 纪要文件提取正文：member 不带文件 → 422（不保存任何东西）；非成员 404
    (("POST", "/api/projects/BANK-A/notes/extract", None), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/notes/extract", None), (404, 404, 403, 403, 403)),
    # 仅现场使用（M4 ③）：member 是 BANK-A 项目经理，对观察 O-01 标注 → 422（只有资料能标，不改数据）；非成员 404
    (("POST", "/api/projects/BANK-A/evidences/O-01/local-only", {"request_ref": "函-1"}), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/evidences/D-01/local-only", {"request_ref": "函-1"}), (404, 404, 403, 403, 403)),
    # 证据改名、删除：member 改名为空标题 → 422（不改数据）；删除不存在的 O-99 → 404；非成员 404
    (("PATCH", "/api/projects/BANK-A/evidences/O-01", {"title": ""}), (422, 404, 403, 403, 403)),
    (("PATCH", "/api/projects/GRID-B/evidences/D-01", {"title": "新标题"}), (404, 404, 403, 403, 403)),
    (("DELETE", "/api/projects/BANK-A/evidences/O-99", None), (404, 404, 403, 403, 403)),
    (("DELETE", "/api/projects/GRID-B/evidences/D-01", None), (404, 404, 403, 403, 403)),
    # 客户同意与摘要卡（M4 ④）：BANK-A 是标准档 → 登记 / 上传 / 模板 422，查看 200；GRID-B（严格档）非成员 404
    (("GET", "/api/projects/BANK-A/consents", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/consents", {"doc_ref": "计划-1", "signed_on": "2026-01-01"}),
     (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/consents/999999/revoke", {"revoke_ref": "撤-1", "received_on": "2026-01-01"}),
     (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/summary-cards", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/summary-cards/template", None), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/summary-cards", {"sign_ref": "QZ-2026-031", "cards": [{"item": "账号复核", "finding": "未复核"}]}),
     (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/summary-cards/S-01/withdraw", None), (404, 404, 403, 403, 403)),
    # 调研助手（四期 E2①）：成员看题目、包、确认单 200；不存在的包 / 事实 404；GRID-B 非成员 404
    (("GET", "/api/projects/BANK-A/survey/questions", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/packs", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/facts", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/mid-basis", None), (200, 404, 403, 403, 403)),   # 六期 A243
    (("GET", "/api/projects/BANK-A/survey/packs/P-99/client.xlsx", None), (404, 404, 403, 403, 403)),   # 六期 A107
    (("POST", "/api/projects/BANK-A/survey/packs/P-99/results", {"pack_hash": "0", "responses": []}),
     (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/facts/999999/confirm", {"confirmed_role": "负责人"}),
     (404, 404, 403, 403, 403)),
    # 答案池（四期 E3①）：成员看池子和抽检队列 200；不存在的事实 404；GRID-B 非成员 404
    (("GET", "/api/projects/BANK-A/survey/pool", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/spot-checks", None), (200, 404, 403, 403, 403)),
    # 现场调研场次会前切片与台账切片（六期 A239）：成员查不存在的场次 404；GRID-B 非成员 404
    (("GET", "/api/projects/BANK-A/research/sessions/9999/brief", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/research/sessions/9999/ledger", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/research/sessions/1/brief", None), (404, 404, 403, 403, 403)),
    # #1780 总成附录 F.4：速记、要点版本历史与恢复到此版；不存在 / 非成员 404
    (("GET", "/api/projects/BANK-A/research/sessions/9999/items/1/history", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/research/sessions/9999/items/1/restore", {"version": 0}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/research/points/9999/history", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/research/points/1/restore", {"version": 0}), (404, 404, 403, 403, 403)),
    # 会上 Agent 提示栏（#1786）：成员查不存在的场次 404；GRID-B 非成员 404
    (("GET", "/api/projects/BANK-A/research/sessions/9999/hints", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/research/sessions/1/hints", None), (404, 404, 403, 403, 403)),
    # 场次离线记录表导出（#1789/#1810）：成员查不存在的场次 404；GRID-B 用户访问 BANK-A 404
    (("GET", "/api/projects/BANK-A/research/sessions/9999/offline.xlsx", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/research/sessions/1/offline.xlsx", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/research/sessions/9999/pack", None), (404, 404, 403, 403, 403)),   # issue 2526
    (("GET", "/api/projects/GRID-B/research/sessions/1/pack", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/facts/999999/spot-check", {"passed": True}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/facts/999999/need-evidence", None), (404, 404, 403, 403, 403)),   # 五期 A60
    (("POST", "/api/projects/BANK-A/survey/facts/999999/revise", {"value": "A", "confirmed_role": "负责人"}),
     (404, 404, 403, 403, 403)),   # 六期 #1186 改事实
    (("POST", "/api/projects/GRID-B/survey/facts/999999/need-evidence", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/survey/pool", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/agenda", None), (200, 404, 403, 403, 403)),   # 四期 E3③
    (("GET", "/api/projects/GRID-B/survey/agenda", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/interview-plan", None), (200, 404, 403, 403, 403)),   # 六期 A106
    (("GET", "/api/projects/GRID-B/survey/interview-plan", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/interview-plan/saved", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/survey/interview-plan/saved", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/survey/interview-plan/export", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/survey/interview-plan/saved/download", None), (404, 404, 403, 403, 403)),   # issue 1825
    (("GET", "/api/projects/GRID-B/survey/onsite?role=x", None), (404, 404, 403, 403, 403)),   # 六期 A109
    (("POST", "/api/projects/GRID-B/survey/onsite/mask", {"text": "x"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/survey/onsite/finish",
      {"role": "x", "day": "2027-03-08", "picks": [{"qid": "q", "pick": "yes"}]}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/survey/onsite/lock", {"role": "x", "day": "2027-03-08"}),   # #1090 C11
     (404, 404, 403, 403, 403)),
    (("DELETE", "/api/projects/GRID-B/survey/onsite/lock?role=x&day=2027-03-08", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/survey/onsite/today",
      {"people": [], "window": {"start": "2027-03-08", "end": "2027-03-08"}, "day": "2027-03-08"}),
     (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/d2", None), (200, 404, 403, 403, 403)),       # 五期 A58
    (("GET", "/api/projects/GRID-B/survey/d2", None), (404, 404, 403, 403, 403)),
    # 受访人称呼超长：长度检查在“D2 已签署 409”之前，与共享库里 BANK-A 的 D2 状态无关
    (("PUT", "/api/projects/BANK-A/survey/d2/basis", {"interviewees": {"运营值班": "长" * 21}}), (422, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/survey/d2/basis", {"focus": "夜间值守"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/survey/d2/pack", None), (404, 404, 403, 403, 403)),   # 五期 A59（成员侧 409/200 见 test_survey_d2）
    # 六期 A105 调研准备：成员看清单与题库候选 200，不存在的条目 404；GRID-B 非成员一律 404
    (("GET", "/api/projects/BANK-A/survey/prep", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/prep/bank", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/prep/items/999999", None), (404, 404, 403, 403, 403)),
    (("PATCH", "/api/projects/BANK-A/survey/prep/items/999999", {"checked": True}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/prep/items/999999/delete", {"reason": "不适用"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/prep/items/999999/restore", None), (404, 404, 403, 403, 403)),
    # 六期 A241 问卷页签：成员看 200，不存在的题 404；GRID-B 非成员一律 404
    (("GET", "/api/projects/BANK-A/survey/q", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/survey/q", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/q/bank", None), (200, 404, 403, 403, 403)),
    (("PATCH", "/api/projects/BANK-A/survey/q/items/999999", {"text": "改"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/q/items/999999/impact", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/q/items/999999/remove", {"choice": "delete", "reason": "x"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/q/items/999999/confirm", {"accept": True}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/prep/map", None), (200, 404, 403, 403, 403)),          # 六期 E5
    (("GET", "/api/projects/GRID-B/survey/prep/map", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/survey/prep/map/na", {"control": "X", "reason": "r"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/prep/items", {"kind": "question", "qid": "SOC-NONE-001"}),
     (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/survey/prep", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/survey/prep", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/survey/prep/bank", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/survey/facts/999999/spot-check", {"passed": False}),
     (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/survey/packs", None), (405, 405, 405, 405, 405)),   # 五期 A59 不再对外生成调研包
    # 客户自评包（四期 E3②）：成员看清单 200；不存在的包 404；GRID-B 非成员 404
    (("GET", "/api/projects/BANK-A/survey/selfeval", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/selfeval", {"pack": "P-99", "respondent_role": "负责人",
                                                       "due_date": "2099-01-01"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/selfeval/S-99/sent", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/survey/selfeval/S-99/template.xlsx", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/selfeval/S-99/import", {"version": 1, "pack_hash": "0", "answers": []}),
     (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/survey/selfeval/S-99/import-xlsx", None), (404, 404, 403, 403, 403)),
    (("DELETE", "/api/projects/BANK-A/survey/selfeval/S-99/import", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/survey/selfeval", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/survey/selfeval", {"pack": "P-01", "respondent_role": "负责人",
                                                       "due_date": "2099-01-01"}), (404, 404, 403, 403, 403)),
    (("DELETE", "/api/projects/GRID-B/survey/selfeval/S-01/import", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/survey/facts", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/consents", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/consents", {"doc_ref": "计划-1", "signed_on": "2026-01-01"}),
     (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/summary-cards", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/summary-cards", {"sign_ref": "QZ-2026-031", "cards": [{"item": "账号复核", "finding": "未复核"}]}),
     (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D7", None), (200, 404, 403, 403, 403)),
    # 六期 #1237 G2 第 8 条：法定须保留工作底稿标注，项目经理 / 咨询业务负责人；缺依据 422，非成员 404
    (("POST", "/api/projects/BANK-A/deliverables/D7/statutory-hold", {"hold": True, "basis": ""}),
     (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D7/statutory-hold", {"hold": False}), (404, 404, 403, 403, 403)),
    (("PUT", "/api/projects/BANK-A/deliverables/D7/outline", OUTLINE), (200, 404, 403, 403, 403)),
    (("PUT", "/api/projects/BANK-A/deliverables/D7/sections/1", SECTION), (201, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D7/sections/1", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D7/sections/1/diff?a=1&b=1", None), (200, 404, 403, 403, 403)),
    # #1780 总成附录 F.4：段落版本历史、恢复到此版（与当前相同 409）；非成员 404
    (("GET", "/api/projects/BANK-A/deliverables/D7/sections/1/history", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deliverables/D7/sections/1/restore", {"version": 1}), (409, 404, 403, 403, 403)),
    # 四期 A32 顾问便利性：Word 回传（成员无文件 422）、知识侧栏、确认卡证据并排；非成员 404
    (("POST", "/api/projects/BANK-A/deliverables/D7/word-return", None), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/word-return", None), (404, 404, 403, 403, 403)),
    # 四期 A43 下载改完传回（成员无文件 422），非成员 404
    (("POST", "/api/projects/BANK-A/deliverables/D7/component-return", None), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/component-return", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D7/sections/1/kb-suggest", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/deliverables/D2/sections/1/kb-suggest", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/confirmations/evidence", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/confirmations/evidence", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/cards", None), (200, 404, 403, 403, 403)),   # 五期 A65 统一卡片
    # 五期 A54 全部按推荐处理：成员 200（没有待处理卡时处理 0 张）；不存在的交付件 404；非成员 404
    (("POST", "/api/projects/BANK-A/deliverables/D4/cards/accept-recommended", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deliverables/D99/cards/accept-recommended", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D4/cards/accept-recommended", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/cards", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/cards/spot-checks", None), (200, 404, 403, 403, 403)),   # 五期 A67 卡片抽检
    (("GET", "/api/projects/GRID-B/cards/spot-checks", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/analysis-desk", None), (200, 404, 403, 403, 403)),   # 五期 A74 判断台
    (("GET", "/api/projects/GRID-B/analysis-desk", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/analysis-desk/findings/F-01", {"action": "confirm"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/gap-judgement", None), (200, 404, 403, 403, 403)),   # 六期 A112 差距判定清单
    (("GET", "/api/projects/GRID-B/gap-judgement", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/gap-judgement/F-01", {"action": "evidence"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/policy-pack", None), (200, 404, 403, 403, 403)),   # 六期 A116 制度包清单页
    (("GET", "/api/projects/GRID-B/policy-pack", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/policy-pack/add", {"file_key": "SOC-F04"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/policy-pack/files/1/remove", {"reason": "x"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/policy-pack/files/1/rename", {"title": "x"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/policy-pack/files/1/mark", {"state": "reviewed"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/policy-pack/files/1/comments/W0-1/decide", {"choice": "keep"}),
     (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/tradeoffs", None), (200, 404, 403, 403, 403)),   # 六期 A114 方案取舍
    (("GET", "/api/projects/GRID-B/tradeoffs", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/tradeoffs/generate", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/tradeoffs/1", {"choice": "A"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/tradeoffs/1/custom-assess", {"text": "x"}), (404, 404, 403, 403, 403)),   # issue 1273
    (("POST", "/api/projects/GRID-B/tradeoffs/1/option", {"key": "A", "cost": "低"}), (404, 404, 403, 403, 403)),   # A244
    (("POST", "/api/projects/GRID-B/tradeoffs/1/recommend", {"key": "A", "reason": "x"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/tradeoffs/1/decider", {"decider": "exec"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/post-interview", None), (200, 404, 403, 403, 403)),   # 六期 A110 访谈后补充
    (("GET", "/api/projects/GRID-B/post-interview", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/post-interview/p:1", {"choice": "confirm"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/gap-judgement/reasons", None), (404, 404, 403, 403, 403)),   # #818
    (("POST", "/api/projects/BANK-A/cards/999999/spot-check", {"passed": True}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/cards/999999/spot-check", {"passed": False}), (404, 404, 403, 403, 403)),
    # 三期 A15 写稿助手：项目成员可用（演示模式流式返回），非成员 404
    (("POST", "/api/projects/BANK-A/deliverables/D7/sections/1/assist", {"prompt": "这一章怎么写？"}), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D7/export", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/deliverables/D2/export", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/outputs", None), (200, 404, 403, 403, 403)),           # 四期 A33
    (("GET", "/api/projects/GRID-B/outputs", None), (404, 404, 403, 403, 403)),
    # 四期 A35 改稿：审阅清单、不满意刷新（口径类只给去向，不排任务），项目成员可用，非成员 404
    (("GET", "/api/projects/BANK-A/deliverables/D7/review-list", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/deliverables/D2/review-list", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deliverables/D7/refresh", {"reason": "口径不对"}), (202, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/refresh", {"reason": "口径不对"}), (404, 404, 403, 403, 403)),
    # 四期 A35③ 按组件改稿：PPT 页、Excel 发现表行，项目成员可看，非成员 404
    (("GET", "/api/projects/BANK-A/deliverables/D7/pages", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/deliverables/D2/pages", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/components/findings", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/components/findings/F-01", {"action": "reject"}), (404, 404, 403, 403, 403)),
    # 改稿差异转候选（三期 F4）：开关默认关，成员也 404；非成员 404、非业务角色 403（开关打开的行为在 test_revision_mining）
    (("POST", "/api/projects/BANK-A/deliverables/D7/revision-candidates", None), (404, 404, 403, 403, 403)),
    # 改稿与驳回特征汇总（四期 F4②）：只给咨询业务负责人、知识管理员，顾问 403（负责人与开关行为在 test_revision_features）
    (("GET", "/api/revision-features/summary", None), (403, 403, 403, 403, 403)),
    (("GET", "/api/revision-features/summary?project=BANK-A", None), (403, 403, 403, 403, 403)),
    # 经验萃取问题（四期 F4③）：只给知识专家，其他角色 403（专家与开关行为在 test_extraction_trigger）
    (("GET", "/api/extraction/questions", None), (403, 403, 403, 403, 403)),
    (("POST", "/api/extraction/questions/1/answer", {"body": "x"}), (403, 403, 403, 403, 403)),
    (("POST", "/api/extraction/questions/1/skip", None), (403, 403, 403, 403, 403)),
    (("POST", "/api/extraction/questions/1/endorse", None), (403, 403, 403, 403, 403)),   # 五期 B46
    # 六期 B49 当下一问与萃取访谈：业务角色可用、只看本人的（开关默认关：pending 返回空，其余 404），非业务角色 403
    (("GET", "/api/ask-now/999999", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/ask-now/999999/answer", {"choice": 0}), (404, 404, 403, 403, 403)),
    (("GET", "/api/interviews/999999", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/interviews/999999/transcript", {"text": "x"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/interviews/999999/confirm", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/interviews/999999/return", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D7/export?format=pptx", None), (200, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/deliverables/D2/outline", OUTLINE), (404, 404, 403, 403, 403)),
    # 四期 A14 D1/D2 表单：成员可看；空表提交 422（必填未填，不写入）；非成员 404
    (("GET", "/api/projects/BANK-A/deliverables/D1/form", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deliverables/D1/form", {"values": {}}), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/form", {"values": {}}), (404, 404, 403, 403, 403)),
    # 四期 A28② 合同导入：成员无文件 422、查状态 200；非成员 404
    (("POST", "/api/projects/BANK-A/deliverables/D1/form/import", None), (422, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D1/form/import", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D1/form/import", None), (404, 404, 403, 403, 403)),
    # 质量门禁与签署（M3 ⑤）：成员可看；发起评审在 test_quality 里测（这里发起会留下排队的评审）。
    # member 是 BANK-A 项目经理：D7 没有评审，提交签署门禁不过 409；不在待签署状态，退回 409
    (("GET", "/api/projects/BANK-A/deliverables/D7/reviews", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D7/reviews/999999", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/reviews", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D7/signoff", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deliverables/D7/signoff/submit", {}), (409, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deliverables/D7/signoff/return", {"comment": "退回理由"}),
     (409, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/signoff/sign", {}), (404, 404, 403, 403, 403)),
    # issue 1880 补签：member 是 BANK-A 项目经理，D7 未签 409；非成员 404（签署人限定在 test_resign_1880）
    (("POST", "/api/projects/BANK-A/deliverables/D7/signoff/resign", {}), (409, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/signoff/resign", {}), (404, 404, 403, 403, 403)),
    # 五期 A按章复核：项目经理复核某章当前版本；member 是 BANK-A 项目经理，D1 已签署 409；非成员 404
    (("POST", "/api/projects/BANK-A/deliverables/D1/signoff/review", {"seq": 1, "version": 1}), (409, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/signoff/review", {"seq": 1, "version": 1}), (404, 404, 403, 403, 403)),
    # 六期 #1133 深度档知识专家审阅：member（BANK-A 项目经理）不是知识专家 403；非成员 404
    (("POST", "/api/projects/BANK-A/deliverables/D7/signoff/expert", {"decision": "approve"}), (403, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/signoff/expert", {"decision": "approve"}), (404, 404, 403, 403, 403)),
    # 六期 #1523 审阅分级：成员可看；member 是 BANK-A 项目经理，D7 为签级不能批量通过 409、降级 422；非成员 404
    (("GET", "/api/projects/BANK-A/deliverables/D7/review-tier", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deliverables/D7/review-tier", {"level": "glance"}), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/review-tier", {"level": "sign"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deliverables/D7/review/bulk-pass", None), (409, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/review/bulk-pass", None), (404, 404, 403, 403, 403)),
    # #1747：通过只给项目经理（非经理 403 在 test_review_tiers_1523 测）；member 是经理，D7 签级 409
    (("POST", "/api/projects/BANK-A/deliverables/D7/review/pass", {"seq": 1}), (409, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/review/pass", {"seq": 1}), (404, 404, 403, 403, 403)),
    # 六期 #1606 定稿按审阅分级：D7 签级没正文，进定稿链被门禁拦 409；非成员 404
    (("POST", "/api/projects/BANK-A/deliverables/D7/finalize", None), (409, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/finalize", None), (404, 404, 403, 403, 403)),
    # 五期 A21 签署锁定依据、更正版、基线包：成员可看；member 是 BANK-A 项目经理，D7 未签署生成更正版 409；非成员 404
    (("GET", "/api/projects/BANK-A/deliverables/D7/basis", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/deliverables/D7/correction", None), (409, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/correction", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/baseline", None), (200, 404, 403, 403, 403)),
    # 交付件页四模式（四期 A26）：D3 合并签、一键修订、客户意见、批量签；非成员 404，规则在 test_a26_deliv 里测
    (("POST", "/api/projects/GRID-B/deliverables/D3/signoff/merged", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D7/revise", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/revise", None), (404, 404, 403, 403, 403)),
    # issue 2476 让 Agent 起草：成员可看，非成员 404；规则在 test_draft_job_2476 里测
    (("GET", "/api/projects/BANK-A/deliverables/D7/draft-jobs", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/draft-jobs", {}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/reopen", {"reason": "客户要求补一章"}), (404, 404, 403, 403, 403)),   # issue 1233
    (("POST", "/api/projects/GRID-B/deliverables/D2/client-feedback", {"items": [{"text": "意见"}]}),
     (404, 404, 403, 403, 403)),
    (("GET", "/api/deliverables/batch-sign", None), (200, 200, 403, 403, 403)),
    # 按关口合签（五期 A76）：成员可看，非成员 404；签只给项目经理（顾问 403、整批拒绝在 test_a76_gate_sign 里测）
    (("GET", "/api/projects/BANK-A/gates/3/sign", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/gates/3/sign", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/gates/sign", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/gates/sign", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/gates/3/sign", {}), (404, 404, 403, 403, 403)),
    # 立项与合同要点卡（四期 A32）：成员可看，非成员 404；写只给项目经理（403 在 test_intake 里测）；
    # 先行启动确认与待确认清单只给咨询业务负责人（顾问一律 403，不暴露项目是否存在）
    (("GET", "/api/projects/BANK-A/intake", None), (200, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/intake/card", {"fields": {}}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/intake/authorizations", {"kind": "x", "signed_on": "2026-11-01"}),
     (422, 404, 403, 403, 403)),
    # 六期 A104：授权台账只读成员可看；签字页核验、承诺签回日期只给项目经理（403 在 test_intake_a104 里测），非成员 404
    (("GET", "/api/projects/BANK-A/intake/authorizations", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/intake/authorizations", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/intake/signature", None), (404, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/intake/promise", {"due": "2026-12-10"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/early-start/approve", None), (403, 403, 403, 403, 403)),
    (("GET", "/api/early-starts", None), (403, 403, 403, 403, 403)),
    # 项目定制项（四期 A30）：成员可看可提，非成员和别的项目的定制项 404；结构类审批只给项目经理，在 test_customizations 里测
    (("GET", "/api/projects/BANK-A/customizations", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/customizations", {"source": "chat", "text": "D4 表格加编号列"}),
     (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/customizations/999999/withdraw", None), (404, 404, 403, 403, 403)),
    # issue 1530：开调研周报只给项目经理（成员 403 在 test_onsite_complete_1530 里测），非成员 404；周报成员可看
    (("POST", "/api/projects/GRID-B/customizations/research-weekly", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/research/weekly", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/research/weekly", None), (404, 404, 403, 403, 403)),
    # 需求页（五期 A73）：变更单、决定记录、修订指令成员可看，非成员 404；变更单确认只给项目经理（普通成员 403 在
    # test_requirements_a73 里测），编号不存在 404
    (("GET", "/api/projects/BANK-A/change-orders", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/change-orders/999999/decide", {"decision": "confirm"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/change-orders/999999/decide", {"decision": "confirm"}), (404, 404, 403, 403, 403)),
    # 变更登记册（六期 A125）：成员可登记（BANK-A 成员登记非法类型 422），非成员 404；变更单导出编号不存在 404
    (("POST", "/api/projects/BANK-A/change-orders", {"request": "补访谈", "kind": "bad"}), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/change-orders", {"request": "补访谈", "kind": "scope"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/change-orders/999999/export.docx", None), (404, 404, 403, 403, 403)),
    # 六期 A227：对照合同基线——成员看不存在的条目 404，非成员 404
    (("GET", "/api/projects/BANK-A/changes/999999/impact", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/changes/999999/impact", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/revision-instructions", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/revision-instructions", None), (404, 404, 403, 403, 403)),
    # D3 事实清单客户确认（六期 A111）：成员可看可导入可处理，非成员 404；导出、导入、处理规则在 test_d3_client_confirm_a111 里测
    (("GET", "/api/projects/BANK-A/d3/client-confirm", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/d3/client-confirm", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/d3/client-confirm/export.xlsx", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/d3/client-confirm/items/999999", {"action": "accept"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/d3/client-confirm/items/999999", {"action": "accept"}), (404, 404, 403, 403, 403)),
    # 客户会议回流（六期 A103）：成员可看可点选，非成员 404；确认只给项目经理（普通成员 403 在 test_meetings_a103 里测）
    (("GET", "/api/projects/BANK-A/meetings", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/closing-report", None), (200, 404, 403, 403, 403)),    # 六期 A118
    (("GET", "/api/projects/GRID-B/closing-report", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/slides-qa/draft", {"stage": "midterm"}), (404, 404, 403, 403, 403)),  # #1231
    (("GET", "/api/projects/GRID-B/meetings", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/meetings/999999", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/meetings/999999/items/1", {"result": "confirm"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/meetings/999999/preview", None), (404, 404, 403, 403, 403)),
    # 六期 A130：驻场日报、会后离线确认表——成员可看，非成员 404
    (("GET", "/api/projects/BANK-A/meetings/999999/offline", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/meetings/999999/offline/apply", {"decisions": []}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/meetings/999999/confirm", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/meetings/999999/corrections", {"text": "x"}), (404, 404, 403, 403, 403)),   # 六期 A167
    (("POST", "/api/projects/GRID-B/meetings/999999/corrections", {"text": "x"}), (404, 404, 403, 403, 403)),
    # D4 工作页与中期汇报（六期 A113）：成员可看，非成员 404；回流确认只给项目经理（普通成员 403 在 test_d4_midterm_a113 里测）
    (("GET", "/api/projects/BANK-A/d4/workpage", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/d4/workpage", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/d4/midterm.pptx", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/d4/midterm-return", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/d4/midterm-return", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/d4/midterm-return/items/1", {"result": "accept"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/d4/midterm-return/preview", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/d4/midterm-return/confirm", None), (404, 404, 403, 403, 403)),
    # 目标方案与实施路线图（六期 A115）：成员可看可下载，非成员 404
    (("GET", "/api/projects/BANK-A/plan/workpage", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/plan/workpage", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/plan/sections/D5/1/writable", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/plan/export.docx", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/plan/review.pptx", None), (404, 404, 403, 403, 403)),
    # 评审 PPT 工作台（六期 A246）：成员可看可改可批注，非成员 404
    (("GET", "/api/projects/BANK-A/plan/review-deck", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/plan/review-deck", None), (404, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/plan/review-deck/slides/target",
      {"title": "x", "points": ["y"], "notes": "", "version": 0}), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/plan/review-deck/slides/target/comments", {"text": "x"}),
     (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/plan/review-deck/slides/target/stale", {"action": "ignore"}),
     (404, 404, 403, 403, 403)),
    # 方案评审回流（六期 A117）：成员可看可录可处理，非成员 404；确认只给项目经理（普通成员 403 在 test_plan_review_a117 里测）
    (("GET", "/api/projects/BANK-A/plan/review-return", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/plan/review-return", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/plan/review-return", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/plan/review-return/opinions", {"text": "x", "target": "D5"}),
     (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/plan/review-return/items/1", {"result": "accept"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/plan/review-return/preview", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/plan/review-return/confirm", None), (404, 404, 403, 403, 403)),
    # 启动包会前版（六期 A102）：成员可看可下载，非成员 404
    (("GET", "/api/projects/BANK-A/kickoff-pack", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/kickoff-pack", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/kickoff-pack/notice", None), (200, 404, 403, 403, 403)),
    # 项目管理横线（六期 A122）：成员可看、可导出周报，非成员 404
    (("GET", "/api/projects/BANK-A/pm", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/pm", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/health", None), (200, 404, 403, 403, 403)),   # 六期 #1149 D13 项目卡五灯
    (("GET", "/api/projects/GRID-B/health", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/health", None), (200, 200, 403, 403, 403)),   # #1422 批量健康：只含本人所在项目，同项目列表
    (("GET", "/api/projects/BANK-A/pm/weekly-report", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/pm/weekly-report/export", {}), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/pm/weekly-report/export", {}), (404, 404, 403, 403, 403)),
    # 项目画像与“只有你知道的”（五期 A56）：成员可看可填，非成员 404；字段与机密级检测在 test_project_profile 里测
    (("GET", "/api/projects/BANK-A/profile", None), (200, 404, 403, 403, 403)),
    (("PUT", "/api/projects/BANK-A/profile", {"values": {}}), (200, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/profile", {"values": {}}), (404, 404, 403, 403, 403)),
    # 项目全景（六期 工序 v2 5.1）：成员可看可填，非成员 404；If-Match、只读维度、机密级检测在 test_project_facts 里测
    (("GET", "/api/projects/BANK-A/facts", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/facts/risks.risks/revisions", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/facts", None), (404, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/facts/risks.risks", {"value": "x"}), (404, 404, 403, 403, 403)),
    # 信息源地图与停用部门（六期 A230，issue 1529）：成员可看，非成员 404
    (("GET", "/api/projects/BANK-A/sources", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/facts/risks.risks/impact", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/sources", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/departments/impact?name=x", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/departments/retire", {"name": "x", "revision": 1}), (404, 404, 403, 403, 403)),
    # 关口 0（#1502）：成员可看，放行只给项目经理（非经理成员 403 在 test_gate0 里测），非成员 404
    (("GET", "/api/projects/BANK-A/gate0", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/gate0/release", None), (404, 404, 403, 403, 403)),
    # 本体版本锁定（#1584）：成员可看，升级 / 保持只给项目经理（非经理成员 403 在 test_ontology_lock 里测），非成员 404
    (("GET", "/api/projects/BANK-A/ontology-lock", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/ontology-lock/decide", {"choice": "keep"}), (404, 404, 403, 403, 403)),
    # 统一三关口与合同映射（#1503）：成员可看，放行与改映射只给项目经理（非经理成员 403 在 test_gates 里测），非成员 404
    (("GET", "/api/projects/BANK-A/gates", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/gates", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/gates/1/release", None), (404, 404, 403, 403, 403)),
    (("PUT", "/api/projects/GRID-B/gates/map", {"entry": "a-0", "revision": 0}), (404, 404, 403, 403, 403)),
    (("POST", "/api/deliverables/batch-sign", {"items": [{"project": "GRID-B"}]}), (200, 200, 403, 403, 403)),
    # 驳回评审 Agent 的阻断（M3 ⑧）：评审不存在 404；非成员 404；驳回规则在 test_quality 里测
    (("POST", "/api/projects/BANK-A/deliverables/D7/reviews/999999/waivers", {"issue": 0, "reason": "理由"}),
     (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/deliverables/D2/reviews/1/waivers", {"issue": 0, "reason": "理由"}),
     (404, 404, 403, 403, 403)),
    # 交付链运行（M3 ④）：成员可看；发起、取消只给项目经理（A29，成员 403 在 test_run_visibility 里测）；发起在 test_runs 里测（这里发起会在 BANK-A 留下排队的运行）
    (("GET", "/api/projects/BANK-A/runs", None),        (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/chain", None),       (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/runs/999999", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/runs", None),       (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/runs/999999/cancel", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/runs/facts", None), (404, 404, 403, 403, 403)),   # issue 2301 重新生成 D3：非成员 404
    (("GET", "/api/confirmations", None),               (200, 200, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/confirmations", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/gateway/check", {"text": "问题"}),  (200, 200, 403, 403, 403)),
    (("GET", "/api/audit", None),                       (403, 403, 403, 200, 403)),
    (("GET", "/api/audit/verify", None),                (403, 403, 403, 200, 403)),
    (("GET", "/api/audit/meta", None),                  (403, 403, 403, 200, 403)),
    (("GET", "/api/audit/export", None),                (403, 403, 403, 200, 403)),
    (("GET", "/api/audit/status", None),                (403, 403, 403, 200, 403)),
    (("GET", "/api/audit/trend", None),                 (403, 403, 403, 200, 403)),   # 六期 #2009
    (("GET", "/api/audit/heads", None),                 (403, 403, 403, 200, 403)),
    # D37：哈希链状态只读入口给咨询业务负责人和审计员（业务负责人 200 在 test_audit_page 里测）
    (("GET", "/api/audit/chain-status", None),          (403, 403, 403, 200, 403)),
    # 六期 A151：删除记录只读列表只给安全审计员（不含资料内容）
    (("GET", "/api/audit/deletions", None),             (403, 403, 403, 200, 403)),
    (("GET", "/api/admin/users", None),                 (403, 403, 200, 403, 403)),
    (("GET", "/api/admin/roles", None),                 (403, 403, 200, 403, 403)),
    (("GET", "/api/admin/usage", None),                 (403, 403, 200, 403, 403)),
    (("GET", "/api/admin/models", None),                (403, 403, 200, 403, 403)),
    (("GET", "/api/admin/config-registry", None),       (403, 403, 200, 403, 403)),   # G3①：只给系统管理员
    (("GET", "/api/admin/config-registry/runtime/versions", None), (403, 403, 200, 403, 403)),   # G3②
    (("GET", "/api/admin/config-registry/eval-gate", None), (403, 403, 200, 403, 403)),   # 五期 F7
    # 六期 C2：运行层二次确认并入负责人审批卡，只给咨询业务负责人；规则与阈值页给知识管理员（提议）和负责人（审批）
    # （负责人、知识管理员的 200 / 403 在 test_rule_set 里测）
    (("GET", "/api/settings/rules", None),              (200, 403, 403, 403, 403)),   # 54-v4：项目经理只读可进
    (("POST", "/api/settings/rules", {"reason": "x", "values": {"reconcile.discovery.window_days": 60}}), (403, 403, 403, 403, 403)),
    (("POST", "/api/settings/rules/rollback", {"reason": "x", "to_version": 0}), (403, 403, 403, 403, 403)),
    (("POST", "/api/settings/rules/writable-default", {"reason": "x", "product": "SOC"}), (403, 403, 403, 403, 403)),
    # A234（#1534）：全景字段清单提议只给知识管理员（201 / 422 在 test_facts_fieldlist 里测）
    (("POST", "/api/settings/rules/fieldlist", {"reason": "x", "product": "SOC", "dimension": "client"}), (403, 403, 403, 403, 403)),
    (("GET", "/api/settings/approvals", None),          (403, 403, 403, 403, 403)),
    (("POST", "/api/settings/approvals/999999/approve", None), (403, 403, 403, 403, 403)),
    (("POST", "/api/settings/approvals/999999/reject", None), (403, 403, 403, 403, 403)),
    (("GET", "/api/admin/agent-grants", None),          (403, 403, 200, 403, 403)),
    (("POST", "/api/admin/users", {"username": "matrix_new"}), (403, 403, 201, 403, 403)),
    (("POST", "/api/admin/users/matrix_target/reset-password", None), (403, 403, 200, 403, 403)),
    (("POST", "/api/admin/users/matrix_target/reset-totp", None),     (403, 403, 200, 403, 403)),
    (("GET", "/api/kb/intake", None),                   (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/deid/weekly", None),              (403, 403, 403, 403, 403)),   # 六期 B62：咨询业务负责人、知识管理员
    (("GET", "/api/kb/items", None),                    (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/items/L4-NOPE/usage", None),      (403, 403, 403, 403, 403)),   # 引用计数只限知识专家、知识管理员（B4）
    (("GET", "/api/projects/BANK-A/kb-line", None), (200, 404, 403, 403, 403)),                # 六期 A91：只给项目成员
    (("GET", "/api/projects/GRID-B/kb-line", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/kb-precheck", None), (200, 404, 403, 403, 403)),          # 六期 A101：只给项目成员
    (("GET", "/api/projects/GRID-B/kb-precheck", None), (404, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/kb-precheck/fill", None), (404, 404, 403, 403, 403)),   # 写只给项目经理（403 在 test_kb_precheck）
    # #1128：知识取舍卡 to 业务负责人（顾问一律 403，不暴露项目是否存在）、cc 项目经理补充意见（非成员 404，余在 test_depth_1128）
    (("POST", "/api/projects/BANK-A/kb-precheck/decide", {"choice": "go"}), (403, 403, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/kb-precheck/note", {"text": "意见"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/kb-tradeoffs", None), (403, 403, 403, 403, 403)),
    # #1128：咨询档位成员可看，改档只给项目经理（理由必填 422），非成员 404
    (("GET", "/api/projects/BANK-A/carryover", None), (200, 404, 403, 403, 403)),   # #1299：只给项目成员；内容另须上一期成员（issue 2280，见 test_carryover_1299）
    (("GET", "/api/projects/GRID-B/carryover", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/depth", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/depth", {"depth": "deep"}), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/GRID-B/depth", {"depth": "deep", "reason": "x"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/deliverables/D7/kb-writable", None), (200, 404, 403, 403, 403)),  # 六期 A90
    (("GET", "/api/projects/GRID-B/deliverables/D7/sections/1/kb-slots", None), (404, 404, 403, 403, 403)),  # 六期 B48①：只给项目成员
    (("POST", "/api/projects/GRID-B/deliverables/D7/sections/1/kb-slots/S1/gap", None), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/assessment", None), (200, 404, 403, 403, 403)),        # A10：只给项目成员
    (("GET", "/api/projects/GRID-B/assessment", None), (404, 404, 403, 403, 403)),
    # 四期 A27：阶段、阶段包、本周简报只给项目成员
    (("GET", "/api/projects/BANK-A/stages/分析/pack", None), (200, 404, 403, 403, 403)),
    (("GET", "/api/kb/search?q=值班", None),            (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/sources", None),                  (403, 403, 403, 403, 403)),   # 来源登记表只限知识专家、知识管理员（B16）
    (("POST", "/api/kb/sources/SR-999999/status", {"to": "trial"}), (403, 403, 403, 403, 403)),
    (("GET", "/api/kb/sources/confirm-queue", None),    (403, 403, 403, 403, 403)),   # 来源确认队列（B25②），同上
    (("POST", "/api/kb/sources/confirm-queue/decide", {"gap_ids": [999999], "decision": "reject"}),
     (403, 403, 403, 403, 403)),
    (("GET", "/api/kb/sources/manual-queue", None),     (403, 403, 403, 403, 403)),   # 需人工下载（四期 B25），同上
    (("GET", "/api/kb/sources/returns", None),          (403, 403, 403, 403, 403)),   # 最近采集批次（#978），同上
    (("GET", "/api/kb/sources/returns/weekly", None),   (403, 403, 403, 403, 403)),   # 六期 #2200 采集量周走势，沿用 _staff，同上
    (("GET", "/api/kb/sources/dispatch", None),         (403, 403, 403, 403, 403)),   # 六期 D29 下发包，只限知识管理员
    (("POST", "/api/kb/sources/returns", None),         (403, 403, 403, 403, 403)),   # 六期 D29 导入回传批次，同上
    (("GET", "/api/kb/sources/alarms", None),           (403, 403, 403, 403, 403)),   # 入库报警卡（四期 B41），同上
    (("POST", "/api/kb/sources/alarms/999999/resolve", None), (403, 403, 403, 403, 403)),
    (("GET", "/api/kb/meta", None),                     (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/stats", None),                    (200, 200, 403, 403, 403)),   # A52 知识健康：业务角色只读，明细只给知识专家、知识管理员
    # 六期 A141 知识全景：全部业务角色只读；未挂载数只给负责人、专家、管理员（字段级，在 test_kb_panorama 里测）
    (("GET", "/api/kb/panorama", None),                 (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/panorama/domains/GOV", None),     (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/panorama/controls/SOC.ORG.01", None), (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/panorama/find?q=SOC", None),      (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/panorama/items/KB-NOPE/relations", None), (404, 404, 403, 403, 403)),   # O9：不存在 404
    (("POST", "/api/kb/panorama/items/KB-NOPE/relations", {"relation": "取代", "to": "KB-NOPE2"}),
     (403, 403, 403, 403, 403)),   # #1695 建立条目关系：只限知识管理员（同下线条目）
    (("GET", "/api/kb/products", None),                 (200, 200, 403, 403, 403)),   # #2620 产品目录：同产品页
    (("GET", "/api/kb/products/SOC", None),             (200, 200, 403, 403, 403)),   # #1751 产品页：业务角色只读，候选数字段级见 test_kb_product_page
    # 六期 #1432 全局搜索：业务角色可用，结果只含本人项目（不越权断言在 test_global_search）
    (("GET", "/api/search?q=BANK", None),               (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/health/overview", None),          (200, 200, 403, 403, 403)),   # 六期 A170（54-v4）：全体业务角色只读
    # #2073（#2010 第 1 项拍板 A，按 v10）：月度计划页签所有登录业务角色只读；调优先级仍只限知识管理员
    (("GET", "/api/kb/health/month-plan", None),        (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/health/month-plan/outcome", None), (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/health/revision-monthly", None),  (200, 200, 403, 403, 403)),
    (("POST", "/api/kb/health/month-plan/priority", {"gap_id": 1, "rank": 1, "reason": "先补这格"}), (403, 403, 403, 403, 403)),
    (("GET", "/api/kb/health/cell?product=SOC&domain=GOV", None), (200, 200, 403, 403, 403)),
    (("GET", "/api/kb/health/discovery", None),         (403, 403, 403, 403, 403)),   # 六期 B72：知识管理员、知识专家
    (("POST", "/api/kb/health/discovery/proposals/1", {"decision": "accept"}), (403, 403, 403, 403, 403)),   # 只限知识专家
    (("POST", "/api/kb/health/discovery/changes/1/approve", {"reason": "合并到上一槽位"}), (403, 403, 403, 403, 403)),
    (("GET", "/api/kb/health/link-pool", None),         (403, 403, 403, 403, 403)),   # 六期 B64：知识管理员、知识专家
    (("GET", "/api/kb/gaps/board", None),               (403, 403, 403, 403, 403)),   # 六期 A138：业务负责人、知识管理员、知识专家
    (("GET", "/api/kb/gaps/purchase", None),            (403, 403, 403, 403, 403)),   # #1234 K2 决定采购：只限咨询业务负责人
    (("POST", "/api/kb/gaps/999999/purchase", {"choice": "buy"}), (403, 403, 403, 403, 403)),
    # 六期 #1689 需求定义、批量转派 / 退回：只限知识管理员
    (("POST", "/api/kb/gaps/999999/define", {"ask": "x"}), (403, 403, 403, 403, 403)),
    (("GET", "/api/kb/gaps/assignees", None),           (403, 403, 403, 403, 403)),
    (("POST", "/api/kb/gaps/batch", {"ids": [1], "action": "return", "reason": "x"}), (403, 403, 403, 403, 403)),
    (("POST", "/api/kb/items/batch", {"doc_ids": ["KB-000001"], "action": "return", "reason": "x"}), (403, 403, 403, 403, 403)),   # #1704 只限知识管理员
    (("POST", "/api/kb/health/link-pool/cards/1", {"decision": "dismiss"}), (403, 403, 403, 403, 403)),   # 只限知识专家
    (("POST", "/api/kb/health/link-pool/items/1", {"control_ids": ["X"]}), (403, 403, 403, 403, 403)),   # #911：知识管理员、知识专家
    (("POST", "/api/kb/health/link-pool/checks/SOC.X.p1", {"ok": True}), (403, 403, 403, 403, 403)),   # #1238：只限知识管理员
    (("GET", "/api/kb/signoff", None),                  (403, 403, 403, 403, 403)),   # #857：知识管理员、知识专家
    (("POST", "/api/kb/signoff/cards/1", {"items": [{"id": "x", "decision": "accept"}]}), (403, 403, 403, 403, 403)),   # 只限知识专家
    (("POST", "/api/kb/signoff/domains", {"items": []}), (403, 403, 403, 403, 403)),
    (("GET", "/api/kb/health/calibration", None),       (403, 403, 403, 403, 403)),   # 六期 B73：知识管理员、知识专家
    (("POST", "/api/kb/health/calibration/1", {"decision": "accept"}), (403, 403, 403, 403, 403)),   # 只限知识专家
    (("GET", "/api/kb/health/month-plan", None),        (200, 200, 403, 403, 403)),   # 六期 B50：业务角色只读
    (("GET", "/api/kb/health/month-plan/outcome", None), (200, 200, 403, 403, 403)),
    (("POST", "/api/kb/health/month-plan/priority", {"gap_id": 1, "rank": 1, "reason": "先补这条"}),
     (403, 403, 403, 403, 403)),   # 调优先级只限知识管理员，须写理由
    (("GET", "/api/kb/health/trial", None),             (403, 403, 403, 403, 403)),   # 六期 B57：同健康总览
    (("POST", "/api/kb/health/trial/1", {"decision": "accept", "reason": "按建议"}), (403, 403, 403, 403, 403)),   # 只限咨询业务负责人
    (("GET", "/api/kb/health/golden", None),            (403, 403, 403, 403, 403)),   # 六期 B61：知识管理员、知识专家
    (("GET", "/api/kb/backfill", None),                 (403, 403, 403, 403, 403)),   # 六期 B85：知识管理员、知识专家
    (("GET", "/api/kb/baseline-review", None),          (403, 403, 403, 403, 403)),   # 六期 C8：知识管理员、知识专家
    (("POST", "/api/kb/baseline-review/1", {"decision": "accept"}), (403, 403, 403, 403, 403)),   # 只限知识专家
    (("POST", "/api/kb/health/golden/1", {"decision": "accept"}), (403, 403, 403, 403, 403)),   # 只限知识专家
    (("GET", "/api/kb/health/revision-monthly", None),  (200, 200, 403, 403, 403)),   # 六期 B51 / A170：业务角色只读
    (("GET", "/api/kb/review-queue", None),             (403, 403, 403, 403, 403)),   # 只限知识专家、知识管理员
    (("GET", "/api/kb/recheck-queue", None),             (403, 403, 403, 403, 403)),   # 只限知识专家、知识管理员
    (("GET", "/api/kb/samples", None),                  (403, 403, 403, 403, 403)),   # 抽检队列（二期 B10），同上
    (("GET", "/api/kb/ingest/exceptions", None),        (403, 403, 403, 403, 403)),   # 例外清单（#1222），同上
    (("POST", "/api/kb/ingest/exceptions/retry", {"batch": "G-x"}), (403, 403, 403, 403, 403)),   # #1860 重新提交，只限知识管理员
    (("POST", "/api/kb/ingest/exceptions/1/resolve", {"decision": "release"}), (403, 403, 403, 403, 403)),   # AC-kact-16 逐条处理，只限知识管理员
    (("POST", "/api/kb/ingest/exceptions/batch", {"action": "confirm", "ids": ["V1"]}), (403, 403, 403, 403, 403)),   # #2040 批量确认 / 退回，只限知识管理员
    (("GET", "/api/kb/batches", None),                  (403, 403, 403, 403, 403)),   # 知识批次（三期 B18），只限知识管理员
    (("GET", "/api/kb/batches/sources", None),          (403, 403, 403, 403, 403)),
    (("POST", "/api/kb/batches", {"kind": "import", "path": "x"}), (403, 403, 403, 403, 403)),
    (("POST", "/api/kb/batches/1/rollback", {"reason": "x"}), (403, 403, 403, 403, 403)),   # #1689 回滚批次
    (("POST", "/api/kb/batches/1/rollback/undo", None), (403, 403, 403, 403, 403)),
    # #2341 总成 6.10 动作表逐行核对：补齐此前只在 PROTECTED、未进矩阵的知识侧动作
    (("GET", "/api/kb/batches/screen", None),           (403, 403, 403, 403, 403)),   # 知识运营批次总览，只限知识管理员
    (("GET", "/api/kb/archive/candidates", None),       (403, 403, 403, 403, 403)),   # 6.10 我的任务 › 归档候选，只限知识侧
    (("GET", "/api/kb/archive", None),                  (403, 403, 403, 403, 403)),
    (("POST", "/api/kb/archive", {"doc_ids": ["L4-NOPE-0000"]}), (403, 403, 403, 403, 403)),   # 一键归档只限知识管理员
    (("POST", "/api/kb/archive/L4-NOPE-0000/restore", None), (403, 403, 403, 403, 403)),
    (("GET", "/api/kb/sources/packs", None),            (403, 403, 403, 403, 403)),   # 6.10 知识运营 › 下发包行，只限知识侧
    (("GET", "/api/kb/sources/packs/PK-9999", None),    (403, 403, 403, 403, 403)),   # AC-kact-15 下发包详情，只读、只限知识侧
    (("GET", "/api/kb/items/L4-NOPE-0000", None),       (404, 404, 403, 403, 403)),   # 6.10 知识全景条目行 → 条目详情：业务角色可读（查无此条 404），系统管理员、审计员不读知识
    (("GET", "/api/projects/BANK-A/deliverables/D1/errata", None), (200, 404, 403, 403, 403)),   # 6.10 工作台“看勘误”：项目成员可看，非成员 404
    (("POST", "/api/kb/items/L4-NOPE-0000/reconfirm", None), (404, 404, 403, 403, 403)),   # 到期复核“仍有效”，只限知识专家（业务角色查无此条 404，同 versions/sample）
    (("POST", "/api/kb/versions/999999/sample", {"decision": "pass"}), (404, 404, 403, 403, 403)),
    (("POST", "/api/kb/versions/agree-agent", {"version_ids": [999999]}), (403, 403, 403, 403, 403)),   # #2227 只限知识专家、知识管理员
    (("GET", "/api/admin/jobs", None),                  (403, 403, 200, 403, 403)),
    (("GET", "/api/model-status", None),                (200, 200, 200, 200, 200)),   # 总成附录 F.3：只读，只计本人排队
    (("POST", "/api/model-status/jobs/999999/resubmit", None), (404, 404, 404, 404, 404)),   # 只限发起人本人
    (("POST", "/api/model-status/jobs/999999/handwrite", None), (404, 404, 404, 404, 404)),
    (("GET", "/api/admin/alerts", None),                (403, 403, 200, 403, 403)),   # 六期 G12
    (("GET", "/api/admin/status-trend", None),          (403, 403, 200, 403, 403)),   # 六期 A192
    (("POST", "/api/admin/jobs/selfcheck", None),       (403, 403, 202, 403, 403)),
    (("GET", "/api/admin/storage", None),               (403, 403, 200, 403, 403)),   # #1152 D39 只给系统管理员
    (("GET", "/api/users/lookup?q=u_", None),           (200, 200, 403, 403, 403)),
    (("POST", "/api/auth/password", {"old_password": "x", "new_password": "y"}),
                                                        (400, 400, 400, 400, 400)),
    (("GET", "/api/agents", None),                      (200, 200, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/conversations", None), (200, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/conversations", {"agent_code": "consultant-lead"}),
                                                        (201, 404, 403, 403, 403)),
    # 对话转交（二期 C2）：对话只有发起人能用，别人的或不存在的一律 404；正常转交在 test_handoff 里测
    (("POST", "/api/conversations/999999/handoff", {"message_id": 1, "agent_code": "research-interview"}),
                                                        (404, 404, 403, 403, 403)),
    # 五期 A63：不选 Agent（平台按页路由）；落地卡只有发起人能处理；已落地的事项目成员可见；公司知识问答给业务角色
    (("POST", "/api/projects/BANK-A/conversations", {"page": "输出 / D4 差距分析"}), (201, 404, 403, 403, 403)),
    (("POST", "/api/conversations/999999/landings/1", {"decision": "confirm"}), (404, 404, 403, 403, 403)),
    (("GET", "/api/projects/BANK-A/landings", None),  (200, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/landings", None),  (404, 404, 403, 403, 403)),
    (("POST", "/api/kb/ask", {"question": ""}),       (422, 422, 403, 403, 403)),
    (("POST", "/api/agents/consultant-lead/tools/project.read", {"project_code": "BANK-A"}),
                                                        (200, 404, 403, 403, 403)),
    (("POST", "/api/agents/kb-builder/tools/project.read", {"project_code": "BANK-A"}),
                                                        (403, 403, 403, 403, 403)),
    # 三期 C6-P（迁移 0045）：咨询协调与咨询师同权（非成员 404）；知识采集在采集机区，任何平台工具 403
    (("POST", "/api/agents/consult-coordinator/tools/project.read", {"project_code": "BANK-A"}),
                                                        (200, 404, 403, 403, 403)),
    (("POST", "/api/agents/kb-collector/tools/kb.search", {"args": {"query": "值班"}}),
                                                        (403, 403, 403, 403, 403)),
    # 去标识检查（三期 C7，迁移 0048）：只授权 kb-builder，不涉及项目；交付侧 Agent 调用一律 403
    (("POST", "/api/agents/kb-builder/tools/deid.check", {"args": {"text": "告警分级按影响范围分三级。"}}),
                                                        (200, 200, 403, 403, 403)),
    (("POST", "/api/agents/report-writer/tools/deid.check", {"args": {"text": "告警分级"}}),
                                                        (403, 403, 403, 403, 403)),
    # 六期 A85：顾问对话只读工具“为什么被拦”（按项目，非成员 404）“我的待办”（本人，不涉及他人项目）；知识侧 Agent 一律 403
    (("POST", "/api/agents/consult-coordinator/tools/help.why_blocked", {"project_code": "BANK-A"}),
                                                        (200, 404, 403, 403, 403)),
    (("POST", "/api/agents/consult-coordinator/tools/help.why_blocked", {"project_code": "GRID-B"}),
                                                        (404, 404, 403, 403, 403)),
    (("POST", "/api/agents/consult-coordinator/tools/help.my_tasks", {}), (200, 200, 403, 403, 403)),
    (("POST", "/api/agents/kb-builder/tools/help.my_tasks", {}), (403, 403, 403, 403, 403)),
    # 六期 A87：查缺口按项目（非成员 404）；知识侧 Agent 403
    (("POST", "/api/agents/consult-coordinator/tools/help.gaps", {"project_code": "BANK-A"}),
                                                        (200, 404, 403, 403, 403)),
    (("POST", "/api/agents/consult-coordinator/tools/help.gaps", {"project_code": "GRID-B"}),
                                                        (404, 404, 403, 403, 403)),
    (("POST", "/api/agents/kb-builder/tools/help.gaps", {"project_code": "BANK-A"}), (403, 403, 403, 403, 403)),
    # 六期 A86：平台帮助检索使用者指导书，不涉及项目；知识侧 Agent 一律 403
    (("POST", "/api/agents/consult-coordinator/tools/help.guide", {"args": {"query": "怎么签署"}}),
                                                        (200, 200, 403, 403, 403)),
    (("POST", "/api/agents/kb-builder/tools/help.guide", {"args": {"query": "怎么签署"}}), (403, 403, 403, 403, 403)),
    # 六期 A206（#1492）：读项目全景 / 建议回流去向 / 导入归类，按项目（非成员 404）；知识侧 Agent 403；导入归类按件型分
    (("POST", "/api/agents/consult-coordinator/tools/project.facts", {"project_code": "BANK-A"}),
                                                        (200, 404, 403, 403, 403)),
    (("POST", "/api/agents/consult-coordinator/tools/project.facts", {"project_code": "GRID-B"}),
                                                        (404, 404, 403, 403, 403)),
    (("POST", "/api/agents/kb-builder/tools/project.facts", {"project_code": "BANK-A"}), (403, 403, 403, 403, 403)),
    (("POST", "/api/agents/report-writer/tools/reflow.suggest", {"project_code": "BANK-A"}),
                                                        (200, 404, 403, 403, 403)),
    (("POST", "/api/agents/compliance-basis/tools/reflow.suggest", {"project_code": "BANK-A"}),
                                                        (403, 403, 403, 403, 403)),
    (("POST", "/api/agents/consult-coordinator/tools/import.match",
      {"project_code": "BANK-A", "args": {"kind": "签回件", "text": "签回的确认表"}}), (200, 404, 403, 403, 403)),
    (("POST", "/api/agents/research-interview/tools/import.match",
      {"project_code": "BANK-A", "args": {"kind": "签回件", "text": "签回的确认表"}}), (403, 404, 403, 403, 403)),
    (("POST", "/api/agents/kb-builder/tools/import.match",
      {"project_code": "BANK-A", "args": {"kind": "访谈", "text": "x"}}), (403, 403, 403, 403, 403)),
    # 知识使用反馈（三期 B29）：member 不给引用位置 → 422（不留数据）；非成员 404（看板接口 /api/kb-usage 已由知识全景取代下线，#1205）
    (("GET", "/api/projects/BANK-A/kb-feedback", None), (422, 404, 403, 403, 403)),
    (("POST", "/api/projects/BANK-A/kb-feedback", {"doc_id": "L4-NOPE", "rating": "useful"}),
                                                        (422, 404, 403, 403, 403)),
    (("GET", "/api/projects/GRID-B/kb-feedback?message_id=1", None), (404, 404, 403, 403, 403)),
]


@pytest.fixture(scope="module")
def clients():
    create_user((CONSULTANT,), username="matrix_target")   # 重置口令、动态码的操作对象
    made = {name: logged_in_client(app, create_user(roles, projects)) for name, (roles, projects) in ACTORS.items()}
    yield made
    for c in made.values():
        c.__exit__(None, None, None)


@pytest.mark.parametrize(("request_", "expected"), MATRIX, ids=[f"{m} {p}" for (m, p, _), _ in MATRIX])
def test_permission_matrix(clients, request_, expected):
    method, path, body = request_
    got = tuple(clients[name].request(method, path, json=body).status_code for name in COLUMNS)
    assert got == expected, f"{method} {path}：{dict(zip(COLUMNS, got))}"


def test_kb_item_alias_same_access_as_doc_id(clients):
    """B15：按别名访问条目，403 / 404 与按现行编号访问完全一致（别名解析在可见性判断之前，不泄露别名存在）。"""
    import secrets

    from app.kb import refs
    from app.models import KbItem

    from .test_kb_refs import _publish

    shown, hidden = _publish("权限矩阵：别名条目"), _publish("权限矩阵：别名下线条目", retire=True)
    pairs = []
    with SessionLocal() as db:
        for doc_id in (shown, hidden):
            alias = f"L5-ALI-MTX-OLD-{secrets.randbelow(90000) + 10000}"
            refs.add_alias(db, alias, db.scalar(select(KbItem.id).where(KbItem.doc_id == doc_id)), "legacy")
            pairs.append((doc_id, alias))
        db.commit()
    expert = logged_in_client(app, create_user(("knowledge_expert",)))
    try:
        cs = {**clients, "expert": expert}
        for doc_id, alias in pairs:
            for suffix in ("", "/usage"):
                by_id = {n: c.get(f"/api/kb/items/{doc_id}{suffix}").status_code for n, c in cs.items()}
                by_alias = {n: c.get(f"/api/kb/items/{alias}{suffix}").status_code for n, c in cs.items()}
                assert by_alias == by_id, f"{suffix}：{by_id} vs {by_alias}"
        assert expert.get(f"/api/kb/items/{pairs[0][1]}").json()["doc_id"] == shown
        assert clients["member"].get(f"/api/kb/items/{pairs[1][1]}").status_code == 404   # 下线条目对顾问不可见
    finally:
        expert.__exit__(None, None, None)


def test_non_member_cannot_resolve_confirmation(clients):
    bank_conf = next(c for c in clients["member"].get("/api/confirmations").json() if c["project_code"] == "BANK-A")
    r = clients["outsider"].post(f"/api/confirmations/{bank_conf['id']}/resolve", json={"resolution": "x"})
    assert r.status_code == 404


def test_allowed_actions_only_after_visibility(clients):
    """六期 F1：项目经理在详情里拿到 manage；非成员仍 404，看不到 allowed_actions，不泄露对象是否存在。"""
    d = clients["member"].get("/api/projects/BANK-A").json()
    assert d["allowed_actions"] == ["manage"]
    assert all("allowed_actions" in c for c in d["confirmations"])
    r = clients["outsider"].get("/api/projects/BANK-A")
    assert r.status_code == 404 and "allowed_actions" not in r.text
    assert all(c["project_code"] != "BANK-A" for c in clients["outsider"].get("/api/confirmations").json())


# ---- 三权分立 ----

@pytest.fixture()
def admin():
    c = logged_in_client(app, create_user(("sys_admin",)))
    yield c
    c.__exit__(None, None, None)


def _lead_client():
    return logged_in_client(app, create_user(("project_lead",)))


def _approve(card: int, ok: bool = True):
    c = _lead_client()
    try:
        return c.post(f"/api/settings/approvals/{card}/{'approve' if ok else 'reject'}")
    finally:
        c.__exit__(None, None, None)


def _user_roles(name: str) -> set[str]:
    with SessionLocal() as db:
        return roles_of(db, db.scalar(select(User).where(User.username == name)).id)


def test_sys_admin_grants_business_role_after_lead_approval_and_is_audited(admin):
    """#1238（总成 7.1）：授角色出业务负责人审批卡，批准前旧值生效，批准后才写入。"""
    name, *_ = create_user()
    r = admin.put(f"/api/admin/users/{name}/roles", json={"roles": ["consultant", "project_lead"]})
    assert r.status_code == 200 and r.json()["roles"] == [] and r.json()["pending_roles"] == ["consultant", "project_lead"]
    card = r.json()["pending_approval"]
    assert _user_roles(name) == set()
    c = _lead_client()
    try:
        cards = {x["id"]: x for x in c.get("/api/settings/approvals").json()["cards"]}
        assert cards[card]["kind"] == "role" and cards[card]["items"][0]["sensitive"] is True
    finally:
        c.__exit__(None, None, None)
    assert admin.post(f"/api/settings/approvals/{card}/approve").status_code == 403      # 系统管理员不是审批人
    assert _approve(card).status_code == 200
    assert _user_roles(name) == {"consultant", "project_lead"}
    assert _approve(card).status_code == 409                                              # 已处理
    with SessionLocal() as db:
        row = db.scalars(select(AuditLog).where(AuditLog.action == "user.roles").order_by(AuditLog.id.desc())).first()
    assert row.result == "allowed" and name in row.detail


def test_role_grant_rejected_keeps_old_roles_and_removal_is_immediate(admin):
    name, *_ = create_user((CONSULTANT, "knowledge_expert"))
    r = admin.put(f"/api/admin/users/{name}/roles", json={"roles": [CONSULTANT, "project_lead"]})
    card = r.json()["pending_approval"]
    assert _user_roles(name) == {CONSULTANT}                         # 减掉的立即生效，加的等审批
    assert admin.put(f"/api/admin/users/{name}/roles", json={"roles": [CONSULTANT, "knowledge_admin"]}).status_code == 409
    assert _approve(card, ok=False).status_code == 200
    assert _user_roles(name) == {CONSULTANT}
    r = admin.put(f"/api/admin/users/{name}/roles", json={"roles": []})
    assert r.status_code == 200 and r.json()["roles"] == [] and r.json()["pending_roles"] is None


def test_role_card_stale_after_roles_changed(admin):
    name, *_ = create_user((CONSULTANT,))
    card = admin.put(f"/api/admin/users/{name}/roles", json={"roles": [CONSULTANT, "project_lead"]}).json()["pending_approval"]
    assert admin.put(f"/api/admin/users/{name}/roles", json={"roles": []}).status_code == 200
    assert _approve(card).status_code == 409 and _user_roles(name) == set()


def test_requester_cannot_approve_own_role_card():
    from app.services import owner_gate

    name, *_ = create_user()
    with SessionLocal() as db:
        v = owner_gate.propose_roles(db, "lead_self", name, set(), {CONSULTANT})
        with pytest.raises(owner_gate.GateError) as e:
            owner_gate.decide(db, "lead_self", v.id, True)
    assert e.value.status == 403 and _user_roles(name) == set()


def test_sys_admin_cannot_grant_auditor(admin):
    name, *_ = create_user((CONSULTANT,))
    r = admin.put(f"/api/admin/users/{name}/roles", json={"roles": ["security_auditor"]})
    assert r.status_code == 403
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        assert roles_of(db, u.id) == {CONSULTANT}
        row = db.scalars(select(AuditLog).where(AuditLog.action == "user.roles").order_by(AuditLog.id.desc())).first()
    assert row.result == "blocked" and "grant_auditor" in row.detail


def test_sys_admin_cannot_change_own_roles_or_disable_self(admin):
    me = admin.get("/api/auth/me").json()["username"]
    assert admin.put(f"/api/admin/users/{me}/roles", json={"roles": ["consultant"]}).status_code == 403
    assert admin.post(f"/api/admin/users/{me}/disable").status_code == 403


def test_sys_admin_cannot_touch_auditor_account(admin):
    name, *_ = create_user(("security_auditor",))
    assert admin.put(f"/api/admin/users/{name}/roles", json={"roles": []}).status_code == 403
    assert admin.post(f"/api/admin/users/{name}/disable").status_code == 403
    assert admin.post(f"/api/admin/users/{name}/unlock").status_code == 403


def test_exclusive_roles_rejected(admin):
    name, *_ = create_user()
    r = admin.put(f"/api/admin/users/{name}/roles", json={"roles": ["sys_admin", "consultant"]})
    assert r.status_code == 422
    with pytest.raises(RoleRuleError):
        with SessionLocal() as db:
            set_roles(db, db.scalar(select(User).where(User.username == name)), {"security_auditor", "sys_admin"}, "t")


def test_becoming_sys_admin_removes_project_memberships(admin):
    name, *_ = create_user((CONSULTANT,), {"MFG-C": "member"})
    r = admin.put(f"/api/admin/users/{name}/roles", json={"roles": ["sys_admin"]})
    assert r.status_code == 200 and _user_roles(name) == {CONSULTANT}          # 批准前原角色不动
    assert _approve(r.json()["pending_approval"]).status_code == 200
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        assert db.scalar(select(ProjectMember).where(ProjectMember.user_id == u.id)) is None


def test_disable_user_ends_their_sessions(admin):
    user = create_user((CONSULTANT,), {"MFG-C": "member"})
    c = logged_in_client(app, user)
    try:
        assert c.get("/api/projects").status_code == 200
        assert admin.post(f"/api/admin/users/{user[0]}/disable").status_code == 200
        assert c.get("/api/projects").status_code == 401
    finally:
        c.__exit__(None, None, None)


def test_auditor_only_via_cli(capsys):
    name, *_ = create_user()
    assert cli_main(["grant-role", "--username", name, "--role", "security_auditor"]) == 0
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        assert roles_of(db, u.id) == {"security_auditor"}
        row = db.scalars(select(AuditLog).where(AuditLog.action == "user.role_grant")
                         .order_by(AuditLog.id.desc())).first()
    assert row.actor == "cli" and name in row.detail
    # 命令行同样执行互斥规则
    assert cli_main(["grant-role", "--username", name, "--role", "consultant"]) == 1
    assert cli_main(["revoke-role", "--username", name, "--role", "security_auditor"]) == 0


def test_role_change_via_cli_ends_sessions_for_exclusive_roles():
    user = create_user((CONSULTANT,), {"MFG-C": "member"})
    c = logged_in_client(app, user)
    try:
        token = c.cookies.get(sessions.COOKIE_NAME)
        assert cli_main(["revoke-role", "--username", user[0], "--role", "consultant"]) == 0
        assert cli_main(["grant-role", "--username", user[0], "--role", "sys_admin"]) == 0
        assert sessions.load(token) is None
    finally:
        c.__exit__(None, None, None)


def test_cli_help_works(capsys):
    """顶层和每个子命令的 --help 都能显示（help 文本里的 % 要写成 %%）。"""
    for argv in (["--help"], *([c, "--help"] for c in ("add-member", "create-project", "retention-report", "deletion-scan", "deletion-report", "kb-eval", "grant-role", "usage-report"))):
        with pytest.raises(SystemExit) as e:
            cli_main(argv)
        assert e.value.code == 0
    assert "add-member" in capsys.readouterr().out


def test_add_member_via_cli_bootstraps_project_without_manager():
    """没有项目经理的项目，网页上无人能加成员；命令行可指定首位经理，写审计，规则与网页一致。"""
    user = create_user((CONSULTANT,))
    c = logged_in_client(app, user)
    try:
        assert c.get("/api/projects/GRID-B").status_code == 404
        assert cli_main(["add-member", "--project", "GRID-B", "--username", user[0], "--role", "manager"]) == 0
        assert c.get("/api/projects/GRID-B").status_code == 200
        with SessionLocal() as db:
            row = db.scalars(select(AuditLog).where(AuditLog.action == "project.member")
                             .order_by(AuditLog.id.desc())).first()
        assert row.actor == "cli" and user[0] in row.detail
        # 唯一的项目经理不能被降级
        assert cli_main(["add-member", "--project", "GRID-B", "--username", user[0], "--role", "member"]) == 1
    finally:
        c.__exit__(None, None, None)
    # 没有业务角色的账号、不存在的项目都拒绝
    admin, *_ = create_user(("sys_admin",))
    assert cli_main(["add-member", "--project", "GRID-B", "--username", admin, "--role", "member"]) == 1
    assert cli_main(["add-member", "--project", "NOPE-X", "--username", user[0], "--role", "member"]) == 1


def test_create_project_via_cli():
    """一期没有网页立项：命令行建项目和 D1～D8，必须定档、指定首位项目经理；只有成员能看到。"""
    import secrets
    code = f"QA-{secrets.token_hex(3).upper()}"
    mgr = create_user((CONSULTANT,))
    other = create_user((CONSULTANT,))
    assert cli_main(["create-project", "--code", code, "--tier", "standard", "--manager", mgr[0],
                     "--industry", "银行"]) == 0
    assert cli_main(["create-project", "--code", code, "--tier", "standard", "--manager", mgr[0]]) == 1   # 重复
    assert cli_main(["create-project", "--code", "某银行", "--tier", "standard", "--manager", mgr[0]]) == 1
    admin, *_ = create_user(("sys_admin",))
    assert cli_main(["create-project", "--code", code + "X", "--tier", "strict", "--manager", admin]) == 1
    c, o = logged_in_client(app, mgr), logged_in_client(app, other)
    try:
        r = c.get(f"/api/projects/{code}")
        assert r.status_code == 200 and r.json()["tier"] == "standard"
        assert [d["code"] for d in r.json()["deliverables"]] == [f"D{i}" for i in range(1, 9)]
        assert o.get(f"/api/projects/{code}").status_code == 404
    finally:
        c.__exit__(None, None, None)
        o.__exit__(None, None, None)
    with SessionLocal() as db:
        row = db.scalars(select(AuditLog).where(AuditLog.action == "project.create")
                         .order_by(AuditLog.id.desc())).first()
    assert row.actor == "cli" and row.project_code == code


# ---- 项目成员管理：只有本项目的项目经理能调整 ----

def test_manager_adds_member_who_then_sees_project():
    manager = logged_in_client(app, create_user((CONSULTANT,), {"GRID-B": "manager"}))
    newcomer_user = create_user((CONSULTANT,))
    newcomer = logged_in_client(app, newcomer_user)
    try:
        assert newcomer.get("/api/projects/GRID-B").status_code == 404
        r = manager.put(f"/api/projects/GRID-B/members/{newcomer_user[0]}", json={"project_role": "member"})
        assert r.status_code == 200
        assert newcomer.get("/api/projects/GRID-B").status_code == 200
        # 普通成员不能再加人
        third, *_ = create_user((CONSULTANT,))
        assert newcomer.put(f"/api/projects/GRID-B/members/{third}", json={"project_role": "member"}).status_code == 403
        # 移出后又看不到
        assert manager.delete(f"/api/projects/GRID-B/members/{newcomer_user[0]}").status_code == 200
        assert newcomer.get("/api/projects/GRID-B").status_code == 404
    finally:
        manager.__exit__(None, None, None)
        newcomer.__exit__(None, None, None)


def test_last_manager_cannot_leave_and_admins_cannot_join():
    with SessionLocal() as db:  # 独立的虚拟项目，不受其他测试加入的成员影响
        db.add(Project(code="TEST-LM", service="SOC 运营体系设计", industry="测试", tier="standard",
                       phase=0, week=1, total_weeks=12, next_milestone=""))
        db.commit()
    user = create_user((CONSULTANT,), {"TEST-LM": "manager"})
    c = logged_in_client(app, user)
    try:
        assert c.delete(f"/api/projects/TEST-LM/members/{user[0]}").status_code == 422
        assert c.put(f"/api/projects/TEST-LM/members/{user[0]}", json={"project_role": "member"}).status_code == 422
        sysadmin, *_ = create_user(("sys_admin",))
        assert c.put(f"/api/projects/TEST-LM/members/{sysadmin}", json={"project_role": "member"}).status_code == 422
    finally:
        c.__exit__(None, None, None)


def test_forbidden_message_names_required_roles() -> None:
    import pytest as _pytest
    from fastapi import HTTPException

    from app.core.permissions import CONSULTANT, KNOWLEDGE_EXPERT, require_any

    dep = require_any(CONSULTANT, KNOWLEDGE_EXPERT)
    with _pytest.raises(HTTPException) as e:
        dep(roles=set())
    assert e.value.status_code == 403
    assert "顾问" in e.value.detail and "知识专家" in e.value.detail


# ---- 五期 A79：授权不先行，所有客户资料入口开头复用 evidence._require_auth（审计第三节第 2 条，红线）----

SECRET_TEXT = "虚拟客户批注原文-A79-不得进审计"


def _gated_entries():
    """(审计 action, 调用)：每个客户资料入口；调用参数只为走到门禁，门禁之后的报错不关心。"""
    from datetime import date as _date

    from app.project import client_ack, client_docs, confirmations, contract_checks, survey

    def d_of(p, code=None):
        return next(d for d in p.deliverables if code is None or d.code == code)

    return [
        ("survey.results", lambda db, u, p: survey.import_results(db, u, p, "SP-NONE", "h", [], "onsite")),
        ("contract.answer", lambda db, u, p: contract_checks.answer(db, u, p, [{"text": SECRET_TEXT}], [], [])),
        ("deliverable.client_comments", lambda db, u, p: client_docs.import_comments(
            db, u, p, d_of(p), SECRET_TEXT.encode())),
        ("project.sign_proof", lambda db, u, p: client_docs.add_proof(
            db, u, p, "scope", _date.today(), 1, "签字页.png", SECRET_TEXT.encode())),
        ("project.client_ack", lambda db, u, p: client_ack.add(
            db, u, p, d_of(p), role="x", confirmed_on=_date.today(), scope=SECRET_TEXT)),
        ("confirmation.create", lambda db, u, p: confirmations.create_feedback(db, u, p, d_of(p), [(None, SECRET_TEXT)])),
    ]


GATED_ACTIONS = [a for a, _ in _gated_entries()]


def _a79_project(intake: bool, tier: str = "standard"):
    from datetime import date as _date

    from app.core.permissions import PROJECT_LEAD

    who = create_user((PROJECT_LEAD,))
    c = logged_in_client(app, who)
    code = f"AU-{secrets.token_hex(3).upper()}"
    body = {"code": code, "tier": tier, "product": "SOC", "industry": "银行/金融"}
    if intake:
        body["intake"] = True
    assert c.post("/api/projects", json=body).status_code == 201

    def sign_all():
        for k in (("annex3", "annex2") if tier == "strict" else ("annex3", "annex1")):
            r = c.post(f"/api/projects/{code}/intake/authorizations",
                       json={"kind": k, "status": "signed", "version": "v1", "signed_on": _date.today().isoformat()})
            assert r.status_code == 200, r.text
    return c, who[0], code, sign_all


def _call(action, code, username):
    fn = dict(_gated_entries())[action]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        u = db.scalar(select(User).where(User.username == username))
        try:
            fn(db, u, p)
        except Exception as e:  # noqa: BLE001  各模块异常类不同，只看状态与提示
            return getattr(e, "status", None), str(getattr(e, "detail", e))
        return 200, ""


def _auth_blocks(code, action):
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == action,
                                                      AuditLog.result == "blocked")))


@pytest.mark.parametrize("tier", ["standard", "strict"])
@pytest.mark.parametrize("action", GATED_ACTIONS)
def test_client_data_entries_refused_until_authorized(action, tier):
    c, username, code, sign_all = _a79_project(True, tier)
    try:
        status, detail = _call(action, code, username)
        assert status == 422 and "授权台账" in detail, (status, detail)
        assert detail.startswith("授权书未签回"), detail                          # 六期 A104 统一提示
        rows = _auth_blocks(code, action)
        assert rows and all("authorization_missing" in r.detail for r in rows)
        assert all(SECRET_TEXT not in r.detail for r in _rows_of(code))          # 审计不记原文
        sign_all()
        status, detail = _call(action, code, username)
        assert "授权台账" not in detail, detail                                    # 已签：过了门禁
    finally:
        c.close()


@pytest.mark.parametrize("action", GATED_ACTIONS)
def test_client_data_entries_legacy_projects_unchanged(action):
    c, username, code, _ = _a79_project(False)
    try:
        status, detail = _call(action, code, username)
        assert "授权台账" not in detail
        assert not [r for r in _auth_blocks(code, action) if "authorization_missing" in r.detail]
    finally:
        c.close()


def _rows_of(code):
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog).where(AuditLog.project_code == code)))


def test_client_comments_http_refused_until_authorized():
    c, _, code, sign_all = _a79_project(True)
    try:
        url = f"/api/projects/{code}/deliverables/D4/client-comments"
        r = c.post(url, files={"file": ("批注.docx", b"x", "application/octet-stream")})
        assert r.status_code == 422 and "授权台账" in r.json()["detail"]
        sign_all()
        r = c.post(url, files={"file": ("批注.docx", b"x", "application/octet-stream")})
        assert "授权台账" not in r.text
    finally:
        c.close()


def test_d1_sign_requires_gate1_and_d2_not_bypassed(monkeypatch):
    """quality.sign 对 D1 查关口 1 进入条件；D2 自动生成（含 worker 兜底）同样不绕过。"""
    from app.models import Deliverable
    from app.project import d2pack, quality

    c, username, code, sign_all = _a79_project(True)
    try:
        with SessionLocal() as db:
            p = db.scalar(select(Project).where(Project.code == code))
            u = db.scalar(select(User).where(User.username == username))
            d1 = next(d for d in p.deliverables if d.code == "D1")
            with pytest.raises(quality.QualityError) as e:
                quality.sign(db, u, p, d1)
            assert e.value.status == 409 and "关口 1" in str(e.value.detail)
            assert quality._sign_reasons(db, u, p, d1)                      # 批量签同口径
            # D1 已被签（旧数据或授权事后撤回）：D2 不自动生成
            d1.status = "signed"
            db.commit()
            monkeypatch.setattr("app.project.autoflow.enabled", lambda: True)
            assert d2pack.generate(db, p, u, d2pack.TRIGGER_D1) is False
            blocked = db.scalars(select(AuditLog).where(AuditLog.project_code == code, AuditLog.action == "d2.generate",
                                                        AuditLog.result == "blocked")).all()
            assert any("gate1_missing" in r.detail for r in blocked)
            assert db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == "D2")).status \
                == "not_started"
    finally:
        c.close()


def test_f2_confirmation_card_only_in_owner_my_tasks():
    """六期 F2（CS6）：确认卡只进处理人的“我的任务”，同项目其他成员清单里不出现；非成员看项目仍 404。"""
    from app.models import Confirmation
    code = f"PF2-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        p = Project(code=code, service="SOC 运营体系设计", industry="银行", tier="standard")
        db.add(p)
        db.commit()
        pid = p.id
    owner = create_user((CONSULTANT,), {code: "member"})
    other = create_user((CONSULTANT,), {code: "member"})
    outsider = create_user((CONSULTANT,))
    with SessionLocal() as db:
        cf = Confirmation(project_id=pid, kind="scope", title="F2 处理人卡", agent="方案设计 Agent", created_by=owner[0])
        db.add(cf)
        db.commit()
        cid = cf.id

    def mine(u) -> set[int]:
        with logged_in_client(app, u) as c:
            return {t["ref_id"] for t in c.get("/api/my-tasks").json()["tasks"] if t["kind"] == "confirmation"}

    assert cid in mine(owner)
    assert cid not in mine(other)
    with logged_in_client(app, outsider) as c:
        assert c.get(f"/api/projects/{code}").status_code == 404


def test_sanitizer_is_tool_internal_review_without_grants():
    """六期 #1490（审视建议 8）：脱敏审查是去标识工具内的模型复查（入库第 3 步），不在 9 个里、名册外保留启用，
    只经 agents/call.py 被 kb/deid_agent.py 调用，不授权任何工具（迁移 0108 收回未使用的 kb.stage_write）。"""
    from app.agents import roster
    from app.kb import deid_agent
    from app.models import Agent, AgentToolGrant

    assert deid_agent.AGENT == "sanitizer" and "sanitizer" not in roster.NINE_CODES
    assert roster.TOOL_LAYER == {"sanitizer": "deid.check"}
    with SessionLocal() as db:
        agent = db.get(Agent, "sanitizer")
        assert agent is not None and agent.enabled and agent.side == "knowledge"
        assert list(db.scalars(select(AgentToolGrant.tool_code).where(AgentToolGrant.agent_code == "sanitizer"))) == []


def test_config_zone_hard_rule_1485():
    """#1485 配置区（模板 / 产品基线升版候选）：知识侧可写候选；交付侧不可写；采集机区一律不可用。
    候选不可直接生效、越区调用审计不含原文的端到端校验见 tests/test_baseline_propose.py。"""
    from app.agents.tools import violates_hard_rule

    assert violates_hard_rule("knowledge", "config", "write") is None
    assert violates_hard_rule("delivery", "config", "write") == "交付侧 Agent 不能写配置区"
    assert violates_hard_rule("collector", "config", "write") is not None


def test_intake_template_candidate_only_knowledge_admin(monkeypatch):
    """六期 A219（统筹初审 #1575）：投料箱登记公司模板候选与 POST /api/settings/templates/candidates 同权——
    只给知识管理员，其他角色投模板 422，不生成候选。"""
    from app.project import doc_templates
    from app.services import storage

    from .test_doc_templates import _tpl

    objs: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, *a, **k: objs.__setitem__(key, data))
    monkeypatch.setattr(storage, "get", lambda area, key: objs[key])
    monkeypatch.setattr(storage, "stat", lambda area, key: object() if key in objs else None)
    monkeypatch.setattr(storage, "delete", lambda area, key: objs.pop(key, None))
    for roles, code in ((("consultant",), 422), (("knowledge_expert",), 422), (("project_lead",), 422),
                        (("knowledge_admin",), 201)):
        c = logged_in_client(app, create_user(roles))
        r = c.post("/api/kb/intake", files={"file": ("母版.docx", _tpl(cover=f"权限矩阵 {roles[0]}"),
                                                     "application/octet-stream")})
        assert r.status_code == code, (roles, r.text)
    assert len(doc_templates.list_candidates()) == 1


def test_kb_health_cell_fields_by_role() -> None:
    """#2236（总成 6.2 第 4 条）：/api/kb/health/cell 状态码不变，字段按角色收窄——顾问（含项目经理）不出槽位、
    条款、待办与去补入口；知识专家、知识管理员、业务负责人拿完整格。"""
    url = "/api/kb/health/cell?product=SOC&domain=GOV"
    for roles, full in ((("consultant",), False), (("knowledge_expert",), True), (("knowledge_admin",), True),
                        (("project_lead",), True)):
        with logged_in_client(app, create_user(roles)) as c:
            r = c.get(url)
        assert r.status_code == 200, roles
        assert ({"slots", "basis", "todo", "fill", "contexts"} <= set(r.json())) is full, roles
        assert {"state", "chapters", "reasons"} <= set(r.json()), roles
