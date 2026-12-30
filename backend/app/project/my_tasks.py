"""三期 B17②“我的任务”：各类待办合一，按影响 × 不确定度排序，每日额度，退回排队由 Agent 重写。

四期试用反馈（负责人 11-25）：原“工作台”并入这里，平台只剩一个待办入口、一套计数口径；/api/workbench 只做兼容。
类别（KINDS，顺序即筛选条顺序）：确认卡、待签署、知识内容审核、知识合规审核、待复审、去标识确认、资料删除确认，
以及抽检、公司做法确认、来源确认、客户自评（四期 E3②：自评包到期前一天、当天提醒发包人，逾期 2 天升级项目经理，
阶段由 worker 的 selfeval.scan_reminders 推进）。
- 只列本人有权处理的（项目类只看本人是成员的项目；待签署只给项目经理；知识类按知识角色；
  去标识给知识管理员；资料删除给业务负责人，不必是成员，只给项目代号）；
  本人按规则不能处理的（作者不能审自己的版本、上传者不能确认去标识、发起人不能确认删除）照样列出、
  写明要谁处理，排在最后，不占额度。
- 知识审核按角色拆成内容审核（知识专家，一键进专家工作台对应卡）和合规审核（知识管理员）；
  一人兼两角色时两项都列。退回任一项即整版退回重写，两项一起隐去。
- #1151 D30/D32：待内容审核的公司做法候选出“公司做法确认”卡、基准数据（BMK）出“基准数据认可”卡（进专家工作台）；
  来源确认按网站聚成一张卡给知识管理员（审批队列“来源确认”页签）。
- #1151 D31：知识审批卡（内容 / 合规审核、公司做法、基准数据、来源确认）3 个工作日未处理标已提醒、排今天必须，
  7 天未处理升级：业务负责人收一张“知识待办超时”汇总卡（只给条数）；规则同确认卡（loops.REMIND_WORKDAYS / ESCALATE_DAYS）。
- 影响 = 引用该对象的在办项目数 + 交付件数（未删除、未验收）；不确定度 = Agent 置信度的补数或“存疑”标记，
  拿不到的按 0。分数 = (1 + 影响权重 × 影响) × (1 + 不确定度权重 × 不确定度)；同分按创建时间从早到晚。
- 每日额度：前 N 项（不含被拦的）当天处理，超出的折叠（folded）。权重和额度在配置里（TASKS_*）。
- 元数据预填：每项带 fields，拿不准的（空着或 Agent 标了存疑）uncertain=True，界面标黄，只做显示。
- 退回：记 task_returns 一条、jobs.enqueue(REWRITE_JOB)；已退回、未重写完的对象不再列出。
  本单只做排队入口，不改 Agent md，处理器只把状态推进到 waiting_agent，等 Agent 接上后重写并置 done。
退回意见先过 guard，只存库；审计只记类别、编号和长度。

四期 A29（《平台规划刷新设计》3.2，统一收件箱）：
- 只显示自己能处理的卡：按规则须由别人处理的（blocked 非空）直接隐藏，不再灰显列出（blocked 字段保留，恒为空）。
- 卡片统一格式：标题、情况（situation）与补充（supplement）两栏、推荐处理按钮（action，放第一个）、
  影响说明（impact_text）、预计分钟数（minutes，按类别估）。顶部：待处理数、预计分钟数合计、本周 AI 已自动办完多少件。
- 网关排队（gateway_queue，六期 #922）：本进程网关排队数或最久等待超过阈值，推卡给系统管理员，恢复正常自动消失。
- 运行告警（ops_alert，六期 #2450）：本进程接口 p95 超 API_P95_ALERT_MS、Prometheus 正在触发的告警，推卡给系统管理员，恢复自动消失。
- 备份超时（backup_overdue，#1152 D39）：超过 26 小时没有成功备份（与 O8 同门槛），推卡给系统管理员，补跑成功自动消失。
- 交付链延迟（run_delay）：AI 在写的一步超过预计用时 2 倍（app/project/panorama.py 的 run_eta），推卡给项目经理。

五期 A84（负责人 12-04；《平台整体设计总成》3.2，《知识中心整体架构》8.1、4.3）：
- 第一层按急缓（LAYERS）：今天必须（今天到期、阻塞下游或已超时）/ 本周（7 天内到期）/ 可以等；
  第二层按事情类型（GROUPS）：签署与确认 / 审批与认可（原审批队列、专家工作台的待办）/ 例外与处置（含投毒）/ 补资料。
- 每张卡带 domain（项目 / 知识）；项目卡与知识卡同一个排序值 priority = 紧迫度 score ÷ 预估工时（MINUTES 折小时）。
- 知识任务只有 5 类（KNOW_TYPES），卡片固定 5 项（Task.card）：做什么、为什么、初稿、预计耗时、截止；
  “为什么”只写引用数，不点名项目和作者。卡片每次按库里实况重算，处理完回来即收卡。
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field, replace
from typing import Any, TypeVar
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import Select, and_, delete, func, inspect, or_, select, type_coerce
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload
from sqlalchemy.types import NullType

from ..core import audit, clock
from ..core.config import get_settings
from ..core.permissions import KNOWLEDGE_ADMIN, KNOWLEDGE_EXPERT, PROJECT_LEAD, PROJECT_MANAGER, SYS_ADMIN, roles_of
from ..kb import review as rv
from ..models import (AgentRun, Job, Confirmation, Deliverable, DeliverableSection, Project, ProjectDeletion, ProjectMember,
                      SectionVersion, TaskReturn, User)
from ..models.kb import KbGap, KbItem, KbReview, KbUpload, KbVersion
from ..models.survey import SelfEvalPack
from ..services import jobs
from . import task_store
from .card_model import OWNER_OF
from .loops import remind_text
from ..core.db import aware, utcnow
from ..models.tasks import TaskItem
from ..core.errors import ServiceError

KINDS: dict[str, str] = {
    "confirmation": "确认卡",
    "deliverable_review": "待签署",
    "expert_review": "专家审阅",                         # 六期 #1133：深度交付签署前知识专家审阅（app/project/quality.py）
    "deliv_sample": "交付件抽检",                        # 六期 #1308：标准深度签署后按比例抽给知识专家事后审阅（app/project/expert_sample.py）
    "kb_content": "知识内容审核",
    "kb_compliance": "知识合规审核",
    "recheck": "待复审",
    "deid": "去标识确认",
    "deletion": "资料删除确认",
    "sample": "抽检",
    "practice": "公司做法确认",
    "kb_recheck": "认可后格子没变好",                   # 走查 C5：认可 / 通过后单格重算没变好，卡回到认可人待处理（app/kb/cell_recheck.py）
    "source_confirm": "来源确认",
    "benchmark": "基准数据认可",                       # #1151 D32：BMK 条目单列，专家认可
    "kb_overdue": "知识待办超时",                     # #1151 D31：知识审批卡 7 天未处理，升级给业务负责人
    "selfeval": "客户自评",
    "poison": "疑似投毒处置",                           # 四期 B42：知识管理员核实、业务负责人批准
    "run_delay": "交付链延迟",
    "incident_contain": "质量事件遏制超时",              # 六期 A143：P1 4 小时、P2 1 个工作日内没遏制，给业务负责人
    "early_start": "先行启动确认",                     # 六期 F2（LD5）：合同未签先行启动，待部门负责人确认（app/project/intake.py）
    "kb_tradeoff": "知识取舍",                         # #1128：是否等补齐，给业务负责人、抄送项目经理（app/project/depth.py）
    "kb_gap": "知识缺口",                               # 五期 B45：萃取题、征集卡（app/kb/gap_plan.py）
    "kb_alarm": "入库报警",                             # 四期 B41⑥：采集回传入库数为 0 或正文率低（app/kb/gap_loop.py）
    "kb_pack": "下发包整包拒收",                        # #1907 AC-kact-06：回传含白名单外网址，整包拒收（app/kb/gap_pool.py rejected_open）
    "extraction": "补经验：回答与认可",               # 六期 F2（EX7）卡名与页标题一致；#696：F4 萃取题、B46 静默萃取候选做法（app/project/extraction_trigger.py）
    "slot_proposal": "新增槽位提议",                    # 六期 B72：零命中聚类（app/kb/demand_discovery.py）
    "slot_change": "槽位删减待认可",                    # 六期 B72：防刷绿，删减或降级须知识专家认可
    "rule_calibration": "规则校准",                     # 六期 B73：签字交付件校准背离（app/kb/sign_calibration.py）
    "rule_change": "规则变更待审",                      # 六期 B57：月度试写校准的阈值调整建议，给业务负责人（app/kb/trial_calibration.py）
    "golden_nominate": "黄金样例认可",                  # 六期 B61：签署终版且客户验收后自动提名（app/kb/golden_nominate.py）
    "capacity_trade": "排不上，需取舍",                 # #791：专家本周工时排满，给负责人（app/project/capacity_trade.py）
    "ingest_exception": "入库例外",                     # #1249：入库流水线例外清单（app/kb/ingest_run.py exceptions），一张汇总卡给知识管理员
    "link_pool": "待挂载池",                            # 六期 B64：只出一张汇总卡给知识管理员（app/kb/link_pool.py）
    "ontology_change": "本体变更待认可",                # 六期 B64：池里同类 ≥ 3 条提议新检查点
    "ontology_check": "本体变更待核对",                # #1264：专家认可的新检查点，知识管理员核对编号与措辞，作者不能自审
    "intake_fields": "投料来源字段待补",                # #746：自动起草推不出来源信息，上传人补齐（app/kb/intake_draft.py）
    "resign": "范围变更后补签",                         # 六期 A248：范围变更纳入后已签的范围与计划确认单待补签（app/project/scope_ripple.py）
    "auth_signback": "授权书签回提醒",                 # 六期 A104：承诺签回日期到了还没签回（app/project/intake.py）
    "meeting_action": "会议行动项",                     # 六期 A222：回流后的行动项给负责人，逾期冒泡（app/project/meeting_reflow.py）
    "meeting_reflow": "会议待回流",                     # 六期 A222：已确认、有打标条目、还没提交回流的会，给项目经理
    "reflow_stale": "需更新汇总",                       # 六期 A222：会议回流改了全景，按受影响文件给文件负责人一张汇总卡
    "meeting_return": "会后回流逾期",                   # issue 1342：会后固定回流材料过了截止未回流（app/project/meeting_returns.py）
    "retro_team": "复盘团队补充",                    # #1339：项目经理填了三问，成员各补一条（app/project/retro.py）
    "slot_signoff": "槽位认可",                         # #857：v0 槽位待产品专家认可（app/kb/expert_signoff.py）
    "domain_review": "统一域复核",                      # #857：12 统一控制域草案待专家复核
    "quarter_review": "季度评审",                       # 六期 A175：给业务负责人（app/services/quarter_review.py）
    "interview": "萃取访谈",                            # 六期 B49④：受访人、知识专家（app/project/interview.py）
    "ask_now": "补经验",                                # 六期 B49②：签署、结项、没按推荐选后的一句话问题（app/project/ask_now.py）
    "approval": "负责人审批",                           # 六期 C2：规则与阈值、运行层敏感项改动（app/services/rule_set.py）
    "gateway_queue": "网关排队",                        # 六期 #922：网关排队超过阈值，给系统管理员（总成 2.3）
    "ops_alert": "运行告警",                            # 六期 #2450：接口 p95 超告警线、Prometheus 正在触发的告警，给系统管理员（v10 4480）
    "model_down": "模型暂不可用",                       # 总成附录 F.3：每次故障给系统管理员一张
    "model_expired": "排队等模型超时",                  # 总成附录 F.3：等满 24 小时转失败，给发起人“重新提交 / 改为手写”
    "backup_overdue": "备份超时",                       # #1152 D39：超过 26 小时没有成功备份，给系统管理员
    "audit_chain": "审计哈希链校验失败",                # 六期 A152：给业务负责人（审计员没有“我的任务”）
    "template_layout": "版式认可",                      # #1586 总成 6.10、A12：公司模板版式变更或签级模板，给知识专家（差异视图）
    "template_approval": "公司模板审批",                # #1150 D20：知识管理员上传的新版本，给业务负责人（app/project/doc_templates.py）
    "kb_archive": "归档候选",                           # #1150 D24：180 天零引用归档候选批卡，给知识管理员（app/kb/cite_archive.py）
    "kb_purchase": "决定采购",                          # #1234 K2：付费标准采集机拿不到原件，给业务负责人（app/kb/gap_purchase.py）
    "client_request": "客户承诺待落实",                 # #1237 G2：客户书面要求 5 个工作日、安全事件 24 小时通知，给项目经理
    "client_overdue": "客户承诺超期",                   # #1237 G2：超过期限未落实，升级给业务负责人（app/project/client_requests.py）
    "material_chase": "资料催收",                       # issue 1681（E4）：约定日期为明天、今天刚到期的资料，给项目经理（app/project/materials.py reminders）
}
# 统一卡片格式：推荐处理按钮文字、预计分钟数、情况栏缺省说明（按类别）
ACTION = {"confirmation": "去确认", "early_start": "去确认", "kb_tradeoff": "去决定", "deliverable_review": "去签署", "expert_review": "去审阅", "deliv_sample": "去抽检", "kb_content": "去审核", "kb_compliance": "去审核",
          "recheck": "去复审", "deid": "去确认", "deletion": "去确认", "sample": "去抽检", "practice": "去认可", "benchmark": "去认可", "kb_overdue": "去督办",
          "source_confirm": "去确认", "selfeval": "去跟进", "run_delay": "去查看", "poison": "去处置", "incident_contain": "去遏制",
          "kb_gap": "去投料", "slot_proposal": "去处理", "slot_change": "去认可", "rule_calibration": "去校准", "rule_change": "去审批",
          "link_pool": "去处理", "ingest_exception": "去查看", "kb_pack": "看包", "ontology_change": "去认可", "ontology_check": "去核对", "intake_fields": "去补齐", "capacity_trade": "去取舍",
          "auth_signback": "去催签", "resign": "去补签", "meeting_return": "去催收", "meeting_action": "去落实", "meeting_reflow": "去回流", "reflow_stale": "去更新", "retro_team": "去补一条", "slot_signoff": "去认可", "domain_review": "去复核", "golden_nominate": "去认可",
          "quarter_review": "去看", "approval": "去审批", "gateway_queue": "去查看", "ops_alert": "去查看", "model_down": "去查看", "model_expired": "去处理", "backup_overdue": "去查看", "audit_chain": "去处理", "interview": "去处理", "ask_now": "去回答",
          "template_approval": "去审批", "template_layout": "去认可", "kb_archive": "去确认", "client_request": "去落实", "client_overdue": "去督办",
          "kb_purchase": "去决定", "material_chase": "去催收", "kb_recheck": "去处理"}
MINUTES = {"confirmation": 2, "early_start": 2, "kb_tradeoff": 3, "deliverable_review": 15, "expert_review": 20, "deliv_sample": 20, "kb_content": 5, "kb_compliance": 3, "recheck": 5, "deid": 3,
           "deletion": 2, "sample": 5, "practice": 3, "benchmark": 3, "kb_overdue": 3, "source_confirm": 2, "selfeval": 2, "run_delay": 2, "poison": 5, "incident_contain": 5,
           "slot_proposal": 5, "slot_change": 3, "rule_calibration": 5, "rule_change": 5, "link_pool": 10, "ingest_exception": 5, "kb_pack": 5, "ontology_change": 10, "ontology_check": 3,
           "intake_fields": 2, "capacity_trade": 5, "auth_signback": 2, "resign": 10, "meeting_return": 2, "meeting_action": 10, "meeting_reflow": 5, "reflow_stale": 15, "retro_team": 3, "golden_nominate": 3, "gateway_queue": 5, "ops_alert": 5, "model_down": 5, "model_expired": 2, "backup_overdue": 10, "audit_chain": 10,
           "interview": 15, "ask_now": 2,
           "slot_signoff": 8, "domain_review": 20, "approval": 3, "quarter_review": 15,
           "template_approval": 5, "template_layout": 5, "kb_archive": 10, "client_request": 10, "client_overdue": 3,
           "kb_purchase": 3, "material_chase": 2, "kb_recheck": 15}         # #857：按条数乘（count），SOC / IRE 各约 1 人天、统一域约 0.5 人天
SITUATION = {"deliverable_review": "交付件已提交，等你签署",
             "expert_review": "深度交付的交付件经项目经理复核，等你审阅后才能签署",
             "deliv_sample": "标准深度交付件已签署并被抽中，请事后审阅；发现问题会登记质量事件", "kb_content": "知识条目待内容审核",
             "kb_compliance": "知识条目待合规审核", "recheck": "已发布条目待复审", "deid": "上传资料去标识待确认",
             "deletion": "项目资料删除申请待确认", "sample": "已发布条目待抽检", "practice": "公司做法待认可", "benchmark": "基准数据待认可",
             "kb_overdue": "知识审批卡超过 7 天没人处理",
             "source_confirm": "新来源待确认", "selfeval": "客户自评包待跟进", "confirmation": "Agent 需要你拍板",
             "slot_proposal": "顾问同类检索反复零命中，可能缺一个槽位",
             "slot_change": "产品配置删减或降级了槽位，认可前仍按原槽位计",
             "rule_calibration": "签字交付件的实际改动与知识可写判断多次不符",
             "rule_change": "月度试写校准发现健康度颜色与试写得分不符，批准后改规则配置升版本才生效",
             "link_pool": "这些条目规则挂不上、Agent 只给了中低置信候选，请确认挂哪些控制项",
             "ontology_change": "同类条目都挂不上现有检查点，提议在控制项下新增检查点", "ontology_check": "专家已认可新检查点，核对编号与措辞后才算定稿",
             "slot_signoff": "槽位规格 v0 待专家认可，认可前不发“知识不足”卡",
             "domain_review": "12 统一控制域仍是草案，复核后升版本",
             "capacity_trade": "知识专家本周可用工时已排满",
             "golden_nominate": "签署终版且客户验收的章节入选本章黄金样例候选",
             "quarter_review": "可写率走势对照签字前修改率、写稿用时、返工次数",
             "interview": "约 15 分钟萃取访谈，沉淀公司做法与经验数值",
             "ask_now": "一句话问题，答案汇总后由知识专家认可才成为公司做法",
             "approval": "设置改动待你审批，批准前旧值继续生效",
             "template_approval": "公司模板新版本待你审批，批准前旧版继续用",
             "template_layout": "公司模板新版本改了版式，认可后才交业务负责人批",
             "kb_archive": "这些条目建条满 180 天且近 180 天零引用，确认后归档（可恢复）",
             "kb_purchase": "付费标准，采集机拿不到原件",
             "material_chase": "资料约定的提供日期快到或刚到，客户还没提供",
             "kb_recheck": "认可后只重算了受影响检查点的格子，格子没变好"}
UNAVAILABLE: set[str] = set()                         # #1151 D30：公司做法确认、来源确认已出卡
CONTENT_KINDS = ("kb_content", "practice", "benchmark")   # 内容审核卡：公司做法、基准数据单列类别，同一入口（专家工作台）
KB_REVIEW_KINDS = (*CONTENT_KINDS, "kb_compliance")
REMIND_KINDS = {*KB_REVIEW_KINDS, "source_confirm"}   # #1151 D31：按待办起始时间提醒、升级
RETURNABLE = {*KB_REVIEW_KINDS, "kb_review", "sample", "recheck", "confirmation"}  # kb_review = 旧类名，兼容
REVIEW_KIND = {"content": "kb_content", "compliance": "kb_compliance"}
PENDING_RETURN = ("queued", "waiting_agent")
REWRITE_JOB = "tasks.rewrite"
KB_FIELDS = (("ref_document", "依据文件"), ("ref_version", "版本"), ("ref_code", "文号或标准号"),
             ("applicability", "适用条件"), ("review_date", "复审日期"))

# 五期 A84（负责人 12-04）：全平台一个“我的任务”，第一层急缓、第二层事情类型；卡片标项目 / 知识；
# 项目卡与知识卡同一个排序值 = 紧迫度（score）÷ 预估工时（MINUTES 折小时，工时参数暂不调）
LAYERS = {"today": "今天必须", "week": "本周", "wait": "可以等"}
GROUPS = {"sign": "签署与确认", "approve": "审批与认可", "exception": "例外与处置", "material": "补资料"}
GROUP_OF = {"confirmation": "sign", "resign": "sign", "deliverable_review": "sign", "expert_review": "sign", "deletion": "sign",
            "early_start": "approve", "kb_tradeoff": "approve",   # issue 2071：总成 5.x 我的任务›审批与认可
            "kb_content": "approve", "kb_compliance": "approve", "recheck": "approve", "sample": "approve", "deliv_sample": "approve",
            "practice": "approve", "benchmark": "approve", "source_confirm": "approve", "kb_overdue": "exception", "extraction": "approve",
            "slot_proposal": "approve", "slot_change": "approve", "rule_calibration": "approve", "rule_change": "approve",
            "ontology_change": "approve", "ontology_check": "approve", "link_pool": "exception", "ingest_exception": "exception", "slot_signoff": "approve", "domain_review": "approve",
            "golden_nominate": "approve", "quarter_review": "approve", "approval": "approve", "template_approval": "approve", "template_layout": "approve", "kb_archive": "approve",
            "poison": "exception", "run_delay": "exception", "client_request": "exception", "client_overdue": "exception", "incident_contain": "exception", "deid": "exception", "kb_alarm": "exception", "kb_pack": "exception",
            "capacity_trade": "exception", "kb_purchase": "exception", "gateway_queue": "exception", "ops_alert": "exception", "model_down": "exception", "model_expired": "exception", "backup_overdue": "exception", "audit_chain": "exception",
            "selfeval": "material", "kb_gap": "material", "intake_fields": "material", "auth_signback": "material", "meeting_return": "material", "meeting_action": "material", "meeting_reflow": "sign", "reflow_stale": "exception", "retro_team": "material",
            "interview": "material", "ask_now": "material",
            "material_chase": "material", "kb_recheck": "exception"}
KNOWLEDGE_KINDS = {"kb_content", "kb_compliance", "recheck", "sample", "practice", "benchmark", "kb_overdue", "source_confirm", "extraction",
                   "poison", "deid", "kb_alarm", "kb_pack", "kb_gap", "slot_proposal", "slot_change", "rule_calibration", "rule_change",
                   "link_pool", "ingest_exception", "ontology_change", "ontology_check", "intake_fields", "capacity_trade", "slot_signoff", "domain_review",
                   "golden_nominate", "interview", "ask_now", "kb_archive", "kb_purchase", "kb_recheck"}
KNOW_TYPES = ("认可", "改稿", "裁决冲突", "补经验", "批新来源")   # 知识任务只有 5 类（知识中心整体架构 8.1）
# 六期 F2（EX8）：“批新来源”按 v3.2 第 286 行归知识管理员 / 负责人，source_confirm、kb_alarm 不派知识专家
KNOW_TYPE = {"kb_content": "认可", "kb_compliance": "认可", "sample": "认可", "practice": "认可", "benchmark": "认可", "extraction": "认可",
             "recheck": "改稿", "source_confirm": "批新来源", "kb_gap": "补经验",
             "slot_proposal": "认可", "slot_change": "认可", "rule_calibration": "认可", "rule_change": "认可", "ontology_change": "认可", "ontology_check": "认可",
             "intake_fields": "补经验", "slot_signoff": "认可", "domain_review": "认可", "golden_nominate": "认可",
             "interview": "补经验", "ask_now": "补经验", "kb_archive": "认可"}
TODAY_KINDS = {"client_overdue", "deliverable_review", "expert_review", "poison", "run_delay", "deid", "incident_contain", "gateway_queue", "ops_alert", "model_down", "model_expired", "backup_overdue", "audit_chain"}     # 阻塞下游或已出事，恒为今天必须
DRAFT = {"kb_content": "已有待审版本，改稿后认可", "kb_compliance": "已有待审版本，核对合规项后认可",
         "sample": "Agent 已发布，抽检核对后认可", "recheck": "已发布版本，核对依据是否仍有效，必要时改稿",
         "practice": "Agent 已起草，改稿后认可", "benchmark": "Agent 已起草数值或区间，核对后认可", "source_confirm": "Agent 已核对域名与许可",
         "extraction": "Agent 已起草候选做法", "kb_gap": "Agent 已列出待补问题",
         "slot_proposal": "已按检索词摘要聚类（审计不记原文）", "slot_change": "已列出改动前后的槽位",
         "rule_calibration": "已按章节汇总签字前改动率与可写判断",
         "rule_change": "已试写打分并给出建议值与理由（不自动改阈值）",
         "link_pool": "Agent 已给出候选控制项", "ontology_change": "已按候选控制项聚类，附候选映射和例子条目", "ontology_check": "已带检查点编号、目标措辞和认可人",
         "intake_fields": "Agent 已起草，补齐来源字段后才能提交审核",
         "slot_signoff": "Agent 已起草槽位规格 v0，逐条采纳、修改或驳回", "domain_review": "已有 12 域草案与默认主域",
         "golden_nominate": "已与本章现有样例比较（每章保留 1～3 份）",
         "quarter_review": "平台已按季度算好四项数字（只看相关，不做归因）",
         "interview": "Agent 已备访谈提纲", "ask_now": "题面与选项已备好，点一下即答",
         "template_approval": "锁定区已检查通过，可试导出样张、与生效版对比",
         "template_layout": "知识管理员已审，左生效版、右本版逐处标出差异",
         "kb_archive": "平台已按引用统计列出候选，勾选后按批归档",
         "kb_purchase": "平台已试 3 次取不到原件，列出买与不买的影响"}
WEEK_DAYS = 7


class TaskError(ServiceError):
    pass


@dataclass
class Weights:
    impact: float
    uncertainty: float
    quota: int


@dataclass
class Task:
    kind: str
    ref_id: int
    title: str
    link: str
    project_code: str = ""
    impact: float = 0.0
    uncertainty: float = 0.0
    blocked: str = ""
    created_ts: float = 0.0
    fields: list[dict] = field(default_factory=list)
    score: float = 0.0
    folded: bool = False
    situation: str = ""
    supplement: str = ""
    impact_text: str = ""
    act: str = ""                                      # 按单条定的按钮文字，空则按类别
    urgent: bool = False                               # A84：阻塞下游或已超时 → 今天必须
    due: date | None = None                            # A84：截止日（有就按它分层）
    grp: str = ""                                      # A84：按单条定的事情类型，空则按类别
    ktype: str = ""                                    # A84：按单条定的知识任务类型，空则按类别
    why: str = ""
    draft: str = ""
    layer: str = ""
    priority: float = 0.0
    count: int = 1                                     # 五期 A93：一张卡代表几条（同批次知识待办聚合）
    batch: str = ""                                    # 知识待办所属入库批次（KbVersion.batch_key）
    refs: tuple[int, ...] = ()                         # 六期 A173：聚合卡代表的各条 ref_id（抽检卡弹框逐条判）
    tab: str = ""                                      # 审批队列页签，聚合卡的链接用
    projects: tuple[int, ...] = ()                     # #791：引用到该条目的在办项目（只用于计数，不外露代号）
    demand: int = 0                                    # #791：知识缺口有几个在做或即将开工的项目要用
    late: bool = False                                 # 六期 F2：已超时提醒（确认卡、自评包、知识缺口），算逾期
    part: int = 0                                      # 六期 F2（F31）：超 15 分钟的聚合卡拆成几份，第几份（0 = 未拆）
    items: list[dict] = field(default_factory=list)    # #1234 K2：超期汇总卡的卡内明细（事项、派给、已等天数），不含正文
    proxy_for: str = ""                                # 六期 #1767（F.7）：代理卡，代谁（用户名）；本人卡为空
    proxy_name: str = ""                               # 代谁的显示名，卡上标“代 〈某人〉”

    def overdue_on(self, today: date) -> bool:
        """逾期：已超时提醒，或截止日已过。驾驶舱“本项目待办 · 逾期”按它数。"""
        return self.late or (self.due is not None and self.due < today)

    @property
    def action(self) -> str:
        return self.act or ACTION.get(self.kind, "去处理")

    @property
    def minutes(self) -> int:
        return MINUTES.get(self.kind, 3) * self.count

    @property
    def domain(self) -> str:
        return "knowledge" if self.kind in KNOWLEDGE_KINDS else "project"

    @property
    def group(self) -> str:
        return self.grp or GROUP_OF.get(self.kind, "exception")

    @property
    def know_type(self) -> str:
        if self.domain != "knowledge" or self.group not in ("approve", "material"):
            return ""
        return self.ktype or KNOW_TYPE.get(self.kind, "认可")

    def layer_on(self, today: date) -> str:
        """今天必须：今天到期、阻塞下游或已超时；本周：7 天内到期；其余可以等。
        没有截止日的知识审批卡：有在办项目引用算本周，否则可以等；其余项目卡算本周。"""
        if self.urgent or self.kind in TODAY_KINDS or (self.due and self.due <= today):
            return "today"
        if self.due:
            return "week" if self.due <= today + timedelta(days=WEEK_DAYS) else "wait"
        if self.domain == "knowledge" and self.group in ("approve", "material"):
            return "week" if self.impact > 0 else "wait"
        return "week"

    def card(self) -> list[dict]:
        """知识任务卡固定 5 项（知识中心整体架构 8.1）；项目卡、例外卡不套。"""
        if not self.know_type:
            return []
        return [{"name": "what", "label": "做什么", "value": f"{self.know_type}：{self.title}"},
                {"name": "why", "label": "为什么", "value": self.why or self.impact_text or "暂无在办项目引用"},
                {"name": "draft", "label": "初稿", "value": self.draft or DRAFT.get(self.kind, "Agent 已起草")},
                {"name": "estimate", "label": "预计耗时", "value": f"约 {self.minutes} 分钟"},
                {"name": "due", "label": "截止", "value": self.due.isoformat() if self.due else "未定（无项目需要日期）"}]

    def fill(self) -> None:
        """补齐统一卡片格式里没单独给的栏：情况取类别说明，补充取预填字段，影响取影响数。"""
        self.situation = self.situation or SITUATION.get(self.kind, KINDS.get(self.kind, self.kind))
        if not self.supplement:
            self.supplement = "；".join(f"{f['label']}：{f['value'] or '待补'}" for f in self.fields)
        if not self.impact_text:
            n = int(self.impact)
            self.impact_text = f"涉及 {n} 项在办项目或交付件" if n else "不影响其他在办事项"


def weights() -> Weights:
    s = get_settings()
    return Weights(impact=s.tasks_impact_weight, uncertainty=s.tasks_uncertainty_weight, quota=s.tasks_daily_quota)


def score(t: Task, w: Weights) -> float:
    return (1 + w.impact * max(t.impact, 0.0)) * (1 + w.uncertainty * max(t.uncertainty, 0.0))


LAYER_ORDER = {k: i for i, k in enumerate(LAYERS)}
CARD_MAX_MINUTES = 15                                  # 六期 F2（F31）：一张卡的预计时长上限


def split_long(tasks: list[Task]) -> list[Task]:
    """F31：一张卡 ≤15 分钟。同批聚合卡（count > 1）超时长的按条数拆成几份，每份仍链到同一处，标“第 i/n 份”。
    单条本身就超 15 分钟的（如统一域复核）不再拆，一份一条。"""
    out: list[Task] = []
    for t in tasks:
        if t.count <= 1 or t.minutes <= CARD_MAX_MINUTES:
            out.append(t)
            continue
        size = max(1, CARD_MAX_MINUTES // MINUTES.get(t.kind, 3))
        sizes = [min(size, t.count - i) for i in range(0, t.count, size)]
        start = 0
        for i, n in enumerate(sizes, 1):
            out.append(replace(t, count=n, part=i, title=f"{t.title}（第 {i}/{len(sizes)} 份，{n} 条）",
                               fields=list(t.fields), refs=t.refs[start:start + n],   # A173：各份只带自己那几条
                               items=t.items if i == 1 else []))   # #1403：卡内明细只随第 1 份下发（试用机每份 14KB × 几十份）
            start += n
    return out


def rank(tasks: list[Task], w: Weights, today: date | None = None) -> list[Task]:
    """A84：先按急缓分层，层内按排序值 = 紧迫度 ÷ 预估工时（项目卡、知识卡同一口径），同值先来的在前。"""
    today = today or clock.today()
    for t in tasks:
        t.score = round(score(t, w), 4)
        t.priority = round(t.score / (t.minutes / 60), 2)
        t.layer = t.layer_on(today)
    return sorted(tasks, key=lambda t: (bool(t.blocked), LAYER_ORDER[t.layer], -t.priority, t.created_ts))


def apply_quota(ranked: list[Task], quota: int) -> int:
    """前 quota 项（不含被拦的）当天处理，其余折叠；返回折叠数。"""
    n = folded = 0
    for t in ranked:
        if t.blocked:
            continue
        n += 1
        t.folded = n > quota
        folded += t.folded
    return folded


def _ts(dt: datetime | None) -> float:
    return dt.timestamp() if dt else 0.0


def _field(name: str, label: str, value: object, uncertain: bool = False) -> dict:
    text = "" if value is None else str(value)
    return {"name": name, "label": label, "value": text, "uncertain": uncertain or not text}


def _live_usage(db: Session) -> dict[str, tuple[set[int], set[int]]]:
    """知识条目 doc_id → (在办项目, 交付件)：章节当前版本引用到该条目，项目未删除、未验收。"""
    rows = db.execute(select(Deliverable.project_id, Deliverable.id, SectionVersion.sources)
                      .join(Project, Project.id == Deliverable.project_id)
                      .join(DeliverableSection, DeliverableSection.deliverable_id == Deliverable.id)
                      .join(SectionVersion, (SectionVersion.section_id == DeliverableSection.id)
                            & (SectionVersion.version == DeliverableSection.current_version))
                      .where(Project.deleted_at.is_(None), Project.accepted_on.is_(None))).all()
    out: dict[str, tuple[set[int], set[int]]] = {}
    for pid, did, src in rows:
        for x in (src or {}).get("knowledge", []):
            if isinstance(x, dict) and x.get("found") and x.get("ref"):
                ps, ds = out.setdefault(str(x["ref"]), (set(), set()))
                ps.add(pid)
                ds.add(did)
    return out


def _kb_uncertainty(v: KbVersion) -> tuple[float, set[str]]:
    """Agent 存疑（decision=flag）= 1；否则取 Agent 给的置信度补数；拿不到为 0。另返回 Agent 标存疑的字段名。"""
    unc, unsure = 0.0, set()
    for r in v.reviews:
        f = r.findings if isinstance(r.findings, dict) else {}
        unsure |= {x for x in f.get("uncertain_fields", []) if isinstance(x, str)}
        if r.decision == "flag":
            unc = 1.0
        conf = f.get("confidence")
        if isinstance(conf, int | float) and 0 <= conf <= 1:
            unc = max(unc, 1 - float(conf))
    return unc, unsure


# #1234 K2 ④：单卡处理页搬到 /kb/card/practice（认可 / 改稿）、/kb/card/version（单版本审阅），旧地址只做跳转
KB_LINK = {"kb_content": "/kb/card/practice?v={id}", "practice": "/kb/card/practice?v={id}", "benchmark": "/kb/card/practice?v={id}",
           "kb_compliance": "/kb/card/version?version={id}",
           "recheck": "/kb/card/version?tab=recheck&version={id}", "sample": "/kb/card/version?tab=sample&version={id}"}


CONFLICT_KINDS = {"kb_content", "practice", "benchmark"}
CONFLICT_SITUATION = "裁决冲突：Agent 判这条和已有条目可能重复或矛盾，卡内选以哪条为准"


def _kb_task(kind: str, v: KbVersion, usage: dict, blocked: str, at: datetime | None, with_fields: bool = True) -> Task:
    """with_fields=False：全组表不显示预填字段，省掉逐卡组装（#1403，放大一档 1.8 万张）。"""
    ps, ds = usage.get(v.item.doc_id, (set(), set()))
    unc, unsure = _kb_uncertainty(v)
    fields = ([_field(n, label, getattr(v, n), n in unsure) for n, label in KB_FIELDS]
              if with_fields and not _LEAN.get() else [])
    # #695：使用反馈待复查的条目列在审批队列“抽检”页签（autopublish.sample_queue），单人发布补复审才在“待复审”页签
    tab = "sample" if kind == "recheck" and v.recheck_state in ("pending", "failed") else kind
    link = KB_LINK.get(tab, "/kb/card/version?version={id}").format(id=v.id)
    situation = act = ""
    if kind in CONFLICT_KINDS:
        from ..kb import expert_bench

        if expert_bench._no_conflict_failed(v)[0]:        # #1234 K2 ②：Agent 判可能重复或冲突，卡内答冲突题（以哪条为准）
            situation, act = CONFLICT_SITUATION, "去裁决"
    t = Task(kind=kind, ref_id=v.id, title=f"{v.item.doc_id} v{v.version} {v.title}", link=link, situation=situation, act=act,
             impact=len(ps) + len(ds), uncertainty=unc, blocked=blocked, created_ts=_ts(at or v.created_at),
             fields=fields, why=f"被 {len(ps)} 个在办项目、{len(ds)} 份交付件引用" if ps else "",
             batch=v.batch_key, tab=tab, projects=tuple(sorted(ps)))
    if kind in CONTENT_KINDS and (dual := _dual_conflict(v)):     # 六期 G3：两家模型结论冲突 → 裁决卡，不并进批次卡
        t.ktype, t.act, t.batch = "裁决冲突", "去裁决", ""
        t.link = f"/kb/card/arbitrate?ref={v.id}"                 # 总成 6.0 第 5 条：裁决视图，两家意见并排选一个 + 理由
        t.situation = f"两家模型审核结论冲突（{dual}），请裁决"
    return t


def _dual_conflict(v: KbVersion) -> str:
    """六期 G3（#1239）：知识审核两家模型一家通过、一家存疑时返回“模型甲 通过 / 模型乙 存疑”，否则空。"""
    for r in v.reviews:
        d = (r.findings or {}).get("dual") if isinstance(r.findings, dict) else None
        if isinstance(d, dict) and d.get("conflict"):
            return " / ".join(f"{x.get('model') or '模型'} {'通过' if x.get('passed') else '存疑'}"
                              for x in (d.get("first") or {}, d.get("second") or {}))
    return ""


def _content_kind(v: KbVersion) -> str:
    """#1151 D30/D32：公司做法候选出“公司做法确认”，其中基准数据（BMK）出“基准数据认可”。"""
    if v.item.knowledge_kind != "practice":
        return "kb_content"
    return "benchmark" if v.item.doc_type == "BMK" else "practice"


def remind_stage(start: datetime | None, now: datetime, timeouts: tuple[int, int] | None = None) -> int:
    """#1151 D31：0 未到；1 已 N 个工作日未处理（提醒）；2 已 M 天未处理（升级）。N、M 取交付规则“任务超时”（#1525）。"""
    from ..services.rule_set import task_timeouts
    from .loops import workdays_between

    if start is None:
        return 0
    remind, escalate = timeouts or task_timeouts()
    start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
    if now - start >= timedelta(days=escalate):
        return 2
    return 1 if workdays_between(beijing(start).date(), beijing(now).date()) >= remind else 0


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _remind(tasks: list[Task], now: datetime) -> None:
    from ..services.rule_set import task_timeouts

    timeouts = task_timeouts()
    for t in tasks:
        if t.kind not in REMIND_KINDS or not t.created_ts:
            continue
        stage = remind_stage(datetime.fromtimestamp(t.created_ts, timezone.utc), now, timeouts)
        if stage:
            t.late = t.urgent = True
            t.situation = ((t.situation or SITUATION.get(t.kind, KINDS.get(t.kind, t.kind)))
                           + remind_text(stage, "业务负责人", timeouts))


def _confirm_queue(db: Session) -> list[dict]:
    """来源确认队列：来源确认卡与超时汇总卡共用一次读取。"""
    from ..kb import gap_pool

    return _once(db, "confirm_queue", lambda: gap_pool.confirm_queue(db))


def _kb_overdue(db: Session, now: datetime, submitted: list[datetime | None] | None = None) -> list[Task]:
    """#1151 D31：超 7 天没人处理的知识待审版本与来源确认缺口，只给条数，业务负责人督办。
    submitted：本次已读过的待审版本提交时间（知识角色的待审路由），没有才另查一次。"""
    from ..services.rule_set import task_timeouts

    cut = now - timedelta(days=task_timeouts()[1])
    versions = submitted if submitted is not None else db.scalars(
        select(KbVersion.submitted_at).where(KbVersion.status == "in_review", KbVersion.submitted_at.is_not(None))).all()
    gaps = [i["opened_at"] for g in _confirm_queue(db) for i in g["items"]]
    old = [t for t in (*versions, *gaps) if (aware(t) or now) <= cut]
    if not old:
        return []
    n_v = sum(1 for t in versions if (aware(t) or now) <= cut)
    return [Task(kind="kb_overdue", ref_id=0, title=f"知识待办超 7 天未处理 {len(old)} 条", link="/kb/card/overdue",
                 items=_overdue_items(db, now, cut),
                 count=len(old), impact=1.0 + min(len(old), 10) * 0.2, urgent=True, late=True,
                 created_ts=_ts(min(aware(t) or now for t in old)),
                 situation=f"待审条目 {n_v} 条、来源确认 {len(old) - n_v} 条超过 7 天",
                 impact_text="知识审批积压会拖慢可写率与在办项目写稿")]


OVERDUE_ROWS = 50                                      # 超期汇总卡卡内明细最多列几条待审版本


def _overdue_items(db: Session, now: datetime, cut: datetime) -> list[dict]:
    """#1234 K2：超期汇总卡卡内督办的明细，与卡上条数同口径（待审版本 + 来源确认）；只给标题、派给谁、已等几天。"""

    pools = {KNOWLEDGE_EXPERT: holders(db, KNOWLEDGE_EXPERT), KNOWLEDGE_ADMIN: holders(db, KNOWLEDGE_ADMIN)}
    late = sorted(version_rows(db, select(KbVersion.id).where(KbVersion.status == "in_review", KbVersion.submitted_at <= cut)
                               .order_by(KbVersion.submitted_at, KbVersion.id).limit(OVERDUE_ROWS)),   # 只取最老的一批
                  key=lambda v: (v.submitted_at, v.id))
    assigned = assigned_map(db) if late else {}       # 与知识专家待审路由共用一次派单结果
    rows = []
    for v in late:
        done = {r.review_role for r in v.reviews if r.decision == "approve"}
        for role, need in rv.ROLE_OF.items():
            if role in rv.required_roles(v) and role not in done:
                who = (assigned.get(v.id) if role == "content" else "") or pick(v.id, rv._authors(v), pools[need])
                kind = _content_kind(v) if role == "content" else REVIEW_KIND[role]
                rows.append({"kind": kind, "kind_name": KINDS.get(kind, kind), "title": f"{v.item.doc_id} v{v.version} {v.title}",
                             "assignee": who, "days": (now - (aware(v.submitted_at) or now)).days})
    admins = pools[KNOWLEDGE_ADMIN]
    for g in _confirm_queue(db):
        late = [i for i in g["items"] if (aware(i["opened_at"]) or now) <= cut]
        if late:
            first = min(aware(i["opened_at"]) or now for i in late)
            who = pick(min(i["id"] for i in g["items"]), set(), admins)
            rows.append({"kind": "source_confirm", "kind_name": KINDS["source_confirm"],
                         "title": f"来源确认：{g['group']}（{len(late)} 条）", "assignee": who,
                         "days": (now - first).days})
    users = {r["assignee"] for r in rows if r["assignee"]}
    names = dict(db.execute(select(User.username, User.display_name).where(User.username.in_(users))).all()) if users else {}
    for r in rows:                                     # 只查出现在明细里的人的显示名
        r["assignee"] = names.get(r["assignee"]) or r["assignee"]
    return sorted(rows, key=lambda r: -r["days"])


def _source_confirm(db: Session, admins: list[str], me: str, routed: bool) -> list[Task]:
    """#1151 D30：来源确认按网站聚成一张卡（与审批队列“来源确认”页签同口径），轮转派给一位知识管理员。"""

    out = []
    for g in _confirm_queue(db):
        items = g["items"]
        ref = min(i["id"] for i in items)
        if routed and pick(ref, set(), admins) != me:
            continue
        out.append(Task(kind="source_confirm", ref_id=ref, title=f"来源确认：{g['group']}（{len(items)} 条）",
                        link=f"/kb/card/source?ref={ref}", count=len(items), impact=1.0 + min(len(items), 10) * 0.1,
                        created_ts=_ts(min(aware(i["opened_at"]) for i in items)),
                        why=f"{len(items)} 个缺口等这个来源"))
    return out


def _norm(kind: str) -> str:
    """知识审核的两个角色（及旧类名 kb_review）退回的是同一个版本，归一后比较。"""
    return "kb_review" if kind in KB_REVIEW_KINDS else kind


def _returned(db: Session) -> set[tuple[str, int]]:
    return {(_norm(k), r) for k, r in db.execute(select(TaskReturn.kind, TaskReturn.ref_id)
                                                 .where(TaskReturn.status.in_(PENDING_RETURN))).all()}


CST = clock.BJ                                         # 六期 A248：全局时点只有一个（app/core/clock.py）


def beijing(t: datetime) -> datetime:
    """六期 F2（CS25/LD19）：给人看的时间一律北京时间；库里无时区的按 UTC。"""
    return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(CST)


def _confirmation_owners(db: Session, pids: set[int]) -> dict[int, set[str]]:
    """各项目的在册成员用户名（判断确认卡发起人是否仍在项目里）。"""
    out: dict[int, set[str]] = {}
    for pid, name in db.execute(select(ProjectMember.project_id, User.username)
                                .join(User, User.id == ProjectMember.user_id)
                                .where(ProjectMember.project_id.in_(pids))):
        out.setdefault(pid, set()).add(name)
    return out


def _confirmation_mine(c: Confirmation, me: str, manager: bool, members: set[str]) -> bool:
    """六期 F2（CS6）：确认卡的处理人。发起对话的顾问（仍在项目里）是处理人；没有发起人或发起人已离组的
    平台卡归项目经理；已升级（remind_stage ≥ 2）的同时进项目经理的清单。处理权限不变，只管谁的清单里出现。"""
    owner = c.created_by if c.created_by in members else ""
    if owner:
        return owner == me or (manager and c.remind_stage >= 2)
    return manager


def _memberships(db: Session, user: User) -> list:
    return _once(db, ("members", user.id), lambda: list(db.execute(select(ProjectMember.project_id, ProjectMember.project_role, Project.code)
                           .join(Project, Project.id == ProjectMember.project_id)
                           .where(ProjectMember.user_id == user.id, Project.deleted_at.is_(None))).all()))


def _roles(db: Session, user: User) -> set[str]:
    return set(_once(db, ("roles", user.id), lambda: roles_of(db, user.id)))


def prefetch_people(db: Session, users: list[User]) -> None:
    """#1403：负责人取舍卡逐位专家收集待办前，一次读齐这些人的角色、所在项目、派给本人的缺口、投料草稿
    （原来每位专家 5 条 SQL，专家越多越慢）。只在 shared_reads 内生效。"""
    from ..kb import gap_plan, intake_draft
    from ..models import UserRole

    if _SHARED.get() is None or not users:
        return
    ids = [u.id for u in users]
    roles: dict[int, set[str]] = {i: set() for i in ids}
    for uid, code in db.execute(select(UserRole.user_id, UserRole.role_code).where(UserRole.user_id.in_(ids))):
        roles[uid].add(code)
    members: dict[int, list] = {i: [] for i in ids}
    for row in db.execute(select(ProjectMember.user_id, ProjectMember.project_id, ProjectMember.project_role, Project.code)
                          .join(Project, Project.id == ProjectMember.project_id)
                          .where(ProjectMember.user_id.in_(ids), Project.deleted_at.is_(None))):
        members[row.user_id].append(row)
    for i in ids:
        _once(db, ("roles", i), lambda i=i: roles[i])
        _once(db, ("members", i), lambda i=i: members[i])
    _once(db, "open_gaps", lambda: gap_plan.open_assigned(db))
    _once(db, "drafts", lambda: intake_draft.pending_by_user(db))


def member_projects(db: Session, user: User) -> int:
    """本人所在的未删除项目数（为 0 时界面给“你还不是任何项目成员”的引导）。"""
    return len(_memberships(db, user))


T = TypeVar("T")
_SHARED: ContextVar[dict | None] = ContextVar("my_tasks_shared", default=None)
_LEAN: ContextVar[bool] = ContextVar("my_tasks_lean", default=False)


@contextmanager
def lean() -> Iterator[None]:
    """#1403：只要卡数、工时、影响（负责人取舍卡逐位专家算排不上的卡），知识卡不组装预填字段。"""
    token = _LEAN.set(True)
    try:
        yield
    finally:
        _LEAN.reset(token)


@contextmanager
def shared_reads() -> Iterator[None]:
    """#950：一次请求里给多人收集待办（负责人的取舍卡要逐位专家算一遍）时，与人无关的读取只做一次。
    只在只读的聚合路径里用；退出即丢弃，不跨请求缓存。已在作用域里时沿用外层。"""
    if _SHARED.get() is not None:
        yield
        return
    token = _SHARED.set({})
    try:
        yield
    finally:
        _SHARED.reset(token)


def _once(db: Session, key: object, fn: Callable[[], T]) -> T:
    memo = _SHARED.get()
    if memo is None:
        return fn()
    k = (id(db), key)
    if k not in memo:
        with task_store.capture() as seen:            # 六期 A195：记下这次共用读取读到的表，命中缓存的来源照样算依赖
            memo[k] = fn()
        memo[("deps", k)] = frozenset(seen)
    else:
        task_store.note(memo.get(("deps", k), ()))
    return memo[k]


def holders(db: Session, role: str) -> list[str]:
    """持有某系统角色的在用账号（排好序，轮转派卡用）。"""
    return _once(db, ("holders", role), lambda: _holders(db, role))


class Row:
    """#1403：只读行。卡片、派单、全组表只读字段，不建 ORM 实例（试用机放大一档 1.2 万版本逐行实例化占大头）；
    字段名与 KbVersion / KbItem / KbReview 相同（v.item、v.reviews 照用），不进会话、不能写回。
    要类型转换的列（JSON、时间、布尔等）读到时才转换（全组表 1.8 万行大多只看几个字段）。"""

    def __init__(self, raw: object, meta: dict[str, tuple[int, Callable[[object], object] | None]]) -> None:
        self._raw = raw
        self._meta = meta

    def __getattr__(self, key: str) -> object:
        meta = self.__dict__.get("_meta")
        if meta is None or key not in meta:
            raise AttributeError(key)
        i, proc = meta[key]
        val = self._raw[i]  # type: ignore[index]
        if proc is not None and val is not None:
            val = proc(val)
        self.__dict__[key] = val
        return val


def _rows(db: Session, model: type, where: object, skip: tuple[str, ...] = (), order: object = None) -> list[Row]:
    """只读列、绕开 ORM 装载与结果类型转换（取驱动原值，转换推迟到 Row 读字段时）。"""
    if db.autoflush:                                   # 与 db.execute 一样先刷出本会话未提交的改动
        db.flush()
    conn = db.connection(bind_arguments={"mapper": inspect(model)})
    attrs = [a for a in inspect(model).column_attrs if a.key not in skip]
    stmt = select(*(type_coerce(a.columns[0], NullType()) for a in attrs)).where(where)
    meta = {a.key: (i, a.columns[0].type.dialect_impl(conn.dialect).result_processor(conn.dialect, None)) for i, a in enumerate(attrs)}
    return [Row(r, meta) for r in conn.execute(stmt if order is None else stmt.order_by(order)).all()]


def version_rows(db: Session, ids: Select) -> list[Row]:
    """ids：选版本 id 的子查询。三条 SQL 读齐版本（不带正文）、条目、审核记录（按 id 先后），拼成只读行。"""
    vs = _rows(db, KbVersion, KbVersion.id.in_(ids), skip=("body",))
    items = {i.id: i for i in _rows(db, KbItem, KbItem.id.in_(ids.with_only_columns(KbVersion.item_id)))}
    reviews: dict[int, list[Row]] = {}
    for r in _rows(db, KbReview, KbReview.version_id.in_(ids), order=KbReview.id):
        reviews.setdefault(r.version_id, []).append(r)
    for v in vs:
        v.item, v.reviews = items.get(v.item_id), reviews.get(v.id, [])
    return vs


def in_review(db: Session) -> list[KbVersion]:
    """#1403：待审版本（只读行，带条目、审核记录，不带正文）一次请求只读一次，待审路由、派单、全组表共用。"""
    return _once(db, "in_review", lambda: version_rows(  # type: ignore[return-value]
        db, select(KbVersion.id).where(KbVersion.status == "in_review")))


def published_queue(db: Session, state: str) -> list[KbVersion]:
    """#1403：在用条目当前版本里待抽检（sample）/ 待复审（recheck：使用反馈待复查）/ 单人发布补复审（single）的只读行。"""
    cond = {"sample": KbVersion.sample_state.in_(("pending", "failed")),
            "recheck": KbVersion.recheck_state.in_(("pending", "failed")),
            "single": KbVersion.single_review.is_(True)}[state]
    live = and_(KbItem.current_version_id == KbVersion.id, cond)
    if state == "sample":                               # 六期 B88：候选不是现行版本，抽检超 3 天的另并入（每版本一张）
        from ..kb import candidate

        from ..kb import agent_sample                   # #2332 方案 B：校准抽中已先生效、待知识专家事后复核的并入
        due = agent_sample.calib_due_ids(db)
        live = or_(live, candidate.sample_overdue(),
                   and_(KbVersion.id.in_(due), or_(KbItem.current_version_id == KbVersion.id,
                                                   KbVersion.status == candidate.STATUS)))
    ids = (select(KbVersion.id).join(KbItem, KbItem.id == KbVersion.item_id)
           .where(KbItem.retired.is_(False), live))
    if state != "recheck":
        return _once(db, ("queue", state), lambda: version_rows(db, ids))  # type: ignore[return-value]
    from ..kb import auto_renew                         # #1586 总成 6.7：依据层到期异常归知识管理员例外清单

    return _once(db, ("queue", state), lambda: [  # type: ignore[return-value]
        v for v in version_rows(db, ids) if not auto_renew.basis_expiry(v)])


def _recheck_queue(db: Session) -> list[KbVersion]:
    """待复审 + 单人发布补复审（去重，按 id）。"""
    seen = {v.id: v for v in (*published_queue(db, "recheck"), *published_queue(db, "single"))}
    return [seen[k] for k in sorted(seen)]


def assigned_map(db: Session) -> dict[int, str]:
    """按专长派单结果（只读），用上面同一批待审版本，不再另查。"""
    from ..kb.expert_ux import assignee_map, pending_of

    return _once(db, "assigned", lambda: assignee_map(db, pending_of(in_review(db))))


def _holders(db: Session, role: str) -> list[str]:
    from ..models import UserRole

    return sorted(set(db.scalars(select(User.username).join(UserRole, UserRole.user_id == User.id)
                                 .where(UserRole.role_code == role, User.is_active.is_(True)))))


def pick(ref_id: int, authors: set[str], pool: list[str]) -> str:
    """A84 补充（试用机：每位专家都看到同一批几千张卡）：知识审核 / 抽检 / 复查卡按人分派，不全员广播。
    按专长派到的（expert_ux.assignee_map）照旧；其余在合格的人里去掉作者、按编号轮转定一人。
    人员不变时结果稳定，不落库、无迁移；只有作者一人时仍派给他（同 review.self_review_allowed 的单人团队）。"""
    cands = [u for u in pool if u not in authors] or pool
    return cands[ref_id % len(cands)] if cands else ""


def recheck_assignee(v: KbVersion, pool: list[str]) -> str:
    """六期 B59（5.5“只通知受影响条目的负责人”）：复审卡派给条目负责人（在合格的知识专家里且不是作者时），否则照旧轮转。

    作者不能复查自己写的版本（单人发布补复审要另一位专家），所以负责人兼作者时仍按轮转派给别人。
    """
    authors = rv._authors(v)
    owner = v.item.owner if v.item is not None else ""
    return owner if owner and owner in pool and owner not in authors else pick(v.id, authors, pool)


def cap_knowledge(ranked: list[Task], cap: int, minutes: int | None = None) -> tuple[list[Task], int]:
    """每人知识任务卡（5 类）按排序值只显示前 cap 张，其余只计数“已排队，由平台按序派发”；项目卡、例外卡不限。

    六期 A97：给了 minutes（知识专家每周可用工时）时，知识卡按排序值累计预计分钟，装不下的也排队。"""
    shown: list[Task] = []
    used = 0
    shown_keys: set[object] = set()
    queued_keys: set[object] = set()
    for t in ranked:
        if t.know_type:
            k = _card_key(t)                           # #1275：同一张卡拆出的各份只占一个名额、只计一次排队
            if (k in queued_keys or (k not in shown_keys and len(shown_keys) >= cap)
                    or (minutes is not None and used + t.minutes > minutes)):
                queued_keys.add(k)
                continue
            shown_keys.add(k)
            used += t.minutes
        shown.append(t)
    return shown, len(queued_keys - shown_keys)


def _card_key(t: Task) -> object:
    """#1275：卡的身份。拆份（F31）的各份同属一张卡；其余每个 Task 自成一张。"""
    return ("part", t.kind, t.ref_id, t.tab, t.batch) if t.part else id(t)


def card_count(tasks: list[Task]) -> int:
    """#1275：按卡数计（徽标、总数、分组计数），同一批次拆出的各份只算一张。"""
    return len({_card_key(t) for t in tasks})


def _tally(tasks: list[Task]) -> defaultdict[object, set[object]]:
    """各维度（全部、类别、分层、事情类型、知识/项目）的卡身份集合，一遍扫完；len() 即 card_count 同口径。"""
    out: defaultdict[object, set[object]] = defaultdict(set)
    for t in tasks:
        k = _card_key(t)
        for dim in ("all", ("kind", t.kind), ("layer", t.layer), ("group", t.group), ("domain", t.domain)):
            out[dim].add(k)
    return out


GROUP_KINDS = {"kb_content": "待内容审核", "kb_compliance": "待合规审核", "sample": "待抽检", "recheck": "待复审"}
GROUP_MIN = 5                                          # 同批次待办达到这个数才聚合；更少的仍一条一卡，可单条退回
GROUP_TAB = {"kb_content": "queue", "kb_compliance": "queue"}   # 审批队列页签（内容、合规都在“待审”）


def _group_kb(tasks: list[Task]) -> list[Task]:
    """五期 A93：同一入库批次（batch_key）、同类别、同页签的知识待办聚合成一张卡（链接带批次筛选）。
    影响、不确定度取批内最大（不累加，免得整批压过其他卡）；预计分钟按条数合计；整批卡不能退回。"""
    buckets: dict[tuple[str, str, str], list[Task]] = {}
    for t in tasks:
        if t.kind in GROUP_KINDS and t.know_type != "裁决冲突":   # #1275：未分批的也合成“未分批”卡；两家模型冲突须逐条裁决，不并
            buckets.setdefault((t.kind, GROUP_TAB.get(t.kind) or t.tab, t.batch), []).append(t)
    merged: dict[int, Task] = {}
    for (kind, tab, batch), rows in buckets.items():
        if len(rows) < GROUP_MIN:
            continue
        rows.sort(key=lambda t: t.ref_id)
        merged[id(rows[0])] = Task(
            kind=kind, ref_id=rows[0].ref_id, title=f"{f'批次 {batch}' if batch else '未分批'} · {len(rows)} 条{GROUP_KINDS[kind]}",
            link=f"/kb/card/batch?kind={kind}&batch={batch}" if batch else f"/kb/card/version?tab={tab}", impact=max(t.impact for t in rows),
            uncertainty=max(t.uncertainty for t in rows), created_ts=min(t.created_ts for t in rows),
            count=len(rows), batch=batch, tab=tab, refs=tuple(t.ref_id for t in rows), projects=tuple(sorted({p for t in rows for p in t.projects})),
            situation=f"同一入库批次的 {len(rows)} 条知识条目{GROUP_KINDS[kind]}",
            impact_text=f"涉及 {len(rows)} 条知识条目")
        for t in rows[1:]:
            merged[id(t)] = None                       # type: ignore[assignment]
    out: list[Task] = []
    for t in tasks:
        if id(t) in merged:
            if merged[id(t)] is not None:
                out.append(merged[id(t)])
        else:
            out.append(t)
    return out


def _review_routes(db: Session, assigned: dict[int, str], pools: dict[str, list[str]]
                   ) -> list[tuple[KbVersion, set[str], bool, list[tuple[str, str, str]]]]:
    """#982：待审版本逐条的作者、是否允许自审、还差哪些角色审及轮转到谁；与看的人无关，shared_reads 里多人共用一次。"""
    out = []
    for v in in_review(db):
        done = {r.review_role for r in v.reviews if r.decision == "approve"}
        authors = rv._authors(v)
        todo = [(role, need, (assigned.get(v.id) if role == "content" else "") or pick(v.id, authors, pools[need]))
                for role, need in rv.ROLE_OF.items() if role in rv.required_roles(v) and role not in done]
        out.append((v, authors, rv.self_review_allowed(v), todo))
    return out


def collect(db: Session, user: User, routed: bool = False) -> list[Task]:
    """我的任务清单：知识待办按批次聚合后的卡片（清单、角标用）；routed 见 collect_items。"""
    out = _group_kb(collect_items(db, user, routed))
    for t in out:
        t.fill()
    return out


@dataclass
class Ctx:
    """一次收集的上下文：本人、角色、在办项目；各来源共用（六期 A195）。"""
    db: Session
    user: User
    routed: bool
    me: str = ""
    roles: set[str] = field(default_factory=set)
    codes: dict[int, str] = field(default_factory=dict)
    managed: set[int] = field(default_factory=set)
    submitted: list[datetime | None] | None = None      # #1151 D31：待审版本提交时间，超时卡复用（kb_review 算出，kb_overdue 用）


@dataclass(frozen=True)
class Source:
    """来源注册表的一项（六期 A195）：一类待办怎么算。kinds 为 None 的是类别不固定的批卡（只在全量收集时算）；
    live=True 的不进待办表（进程内状态，读时现算，不查库）。guard 为 False 的整类跳过，不查库。"""
    name: str
    fn: Callable[[Ctx], list[Task]]
    kinds: frozenset[str] | set[str] | None = None
    guard: Callable[[Ctx], bool] | None = None
    live: bool = False


def _ctx(db: Session, user: User, routed: bool) -> Ctx:
    live = _memberships(db, user)
    return Ctx(db=db, user=user, routed=routed, me=user.username, roles=_roles(db, user),
               codes={m.project_id: m.code for m in live},
               managed={m.project_id for m in live if m.project_role == PROJECT_MANAGER})


def _wanted(kinds: set[str] | None) -> list[Source]:
    if kinds is None:
        return list(SOURCES)
    return [s for s in SOURCES if s.kinds is not None and s.kinds & kinds]


def compute(db: Session, user: User, routed: bool, names: set[str] | None = None,
            kinds: set[str] | None = None) -> dict[str, list[Task]]:
    """按来源算待办（未过滤退回、未加提醒、未补齐卡片栏）；names / kinds 只算这几类（六期 A195：退回只算本类）。"""
    c = _ctx(db, user, routed)
    out: dict[str, list[Task]] = {}
    for s in _wanted(kinds):
        if names is not None and s.name not in names:
            continue
        out[s.name] = s.fn(c) if s.guard is None or s.guard(c) else []
    return out


def finish(db: Session, tasks: list[Task]) -> list[Task]:
    """收尾：去掉已退回的、别人的（blocked）卡，加超时提醒，补齐卡片栏。"""
    gone = _once(db, "returned", lambda: _returned(db))
    out = [t for t in tasks if (_norm(t.kind), t.ref_id) not in gone and not t.blocked]   # A29：别人的卡隐藏
    _remind(out, _utcnow())
    for t in out:
        t.fill()
    return out


def collect_items(db: Session, user: User, routed: bool = False, kinds: set[str] | None = None) -> list[Task]:
    """逐条的待办（不聚合，现算不读待办表）：退回、专家工作台按单条版本取，用这个。
    routed=True（“我的任务”列表，A84）：知识审核 / 抽检 / 复查卡只给分派到的那一人；False（退回、专家工作台等
    处理入口）：照旧按角色判定能否处理，分派只管谁的清单里出现，不收紧处理权限。kinds：只算含这些类别的来源。"""
    got = compute(db, user, routed, kinds=kinds)
    return finish(db, [t for s in SOURCES for t in got.get(s.name, [])])


def _src_confirmation(c: Ctx) -> list[Task]:
    db, me, routed, codes, managed = c.db, c.me, c.routed, c.codes, c.managed
    tasks: list[Task] = []
    owners = _confirmation_owners(db, set(codes)) if routed else {}
    for c in db.scalars(select(Confirmation).where(Confirmation.status == "open",
                                                   Confirmation.project_id.in_(codes))):
        if routed and not _confirmation_mine(c, me, c.project_id in managed, owners.get(c.project_id, set())):
            continue                                    # 六期 F2（CS6）：确认卡只派给处理人，不给全体成员
        if OWNER_OF.get(c.kind) == "manager" and c.project_id not in managed:
            continue                                    # 六期 F1：定制项审批卡只进项目经理的待办
        code = codes[c.project_id]
        unsure = not c.recommendation                   # Agent 没给推荐 = 存疑
        tasks.append(Task(kind="confirmation", ref_id=c.id, title=c.title + remind_text(c.remind_stage),
                          project_code=code, link=f"/project/{code}?focus=card:{c.id}",   # 六期 F2：深链直达这张卡
                          impact=1 + bool(c.deliverable_code) + c.remind_stage, late=c.remind_stage > 0,   # 四期 A31⑤：提醒、升级只提前排序
                          urgent=bool(c.deliverable_code) or c.remind_stage > 0,  # A84：卡着交付件或已超时
                          uncertainty=1.0 if unsure else 0.0, created_ts=_ts(c.created_at),
                          situation=f"{c.kind}：{c.reason}"[:80] if c.reason else c.kind,
                          impact_text=c.impact[:80],
                          fields=[_field("recommendation", "推荐选项", c.recommendation),
                                  _field("deliverable_code", "关联交付件", c.deliverable_code)]))
    return tasks


def _src_selfeval(c: Ctx) -> list[Task]:
    db, me, codes, managed = c.db, c.me, c.codes, c.managed
    tasks: list[Task] = []
    from .selfeval import OPEN, STAGE_TEXT

    for sp in db.scalars(select(SelfEvalPack).where(SelfEvalPack.project_id.in_(codes),
                                                    SelfEvalPack.status.in_(OPEN), SelfEvalPack.remind_stage > 0)):
        if sp.created_by != me and not (sp.remind_stage == 3 and sp.project_id in managed):
            continue
        code = codes[sp.project_id]
        tasks.append(Task(kind="selfeval", ref_id=sp.id, project_code=code, link=f"/project/{code}/n2-prep?tab=survey",
                          title=f"客户自评包 {sp.code}（{sp.respondent_role}）{STAGE_TEXT[sp.remind_stage]}",
                          impact=2.0 if sp.remind_stage == 3 else 1.0, created_ts=_ts(sp.created_at),
                          due=sp.due_date, urgent=sp.remind_stage == 3, late=sp.remind_stage == 3,
                          fields=[_field("due_date", "截止日", sp.due_date.isoformat())]))
    return tasks


def _src_deliverable_review(c: Ctx) -> list[Task]:
    db, codes, managed = c.db, c.codes, c.managed
    tasks: list[Task] = []
    for d in db.scalars(select(Deliverable).where(Deliverable.status == "review",
                                                  Deliverable.project_id.in_(managed))):
        code = codes[d.project_id]
        tasks.append(Task(kind="deliverable_review", ref_id=d.id, title=d.title, project_code=code,
                          link=f"/project/{code}/docs?d={d.code}", impact=2.0))
    return tasks


def _src_run_delay(c: Ctx) -> list[Task]:
    db, codes, managed = c.db, c.codes, c.managed
    tasks: list[Task] = []
    tasks += _delays(db, managed, codes)
    return tasks


def _src_client_request(c: Ctx) -> list[Task]:
    db, codes, managed = c.db, c.codes, c.managed
    tasks: list[Task] = []
    tasks += _client_requests(db, managed, codes)
    return tasks


def _src_auth_signback(c: Ctx) -> list[Task]:
    db, codes, managed = c.db, c.codes, c.managed
    tasks: list[Task] = []
    from .intake import signback_reminders                   # 六期 A104：授权书承诺签回到期提醒

    today = clock.today()
    for p, due in signback_reminders(db, managed, today):
        code = codes[p.id]
        tasks.append(Task(kind="auth_signback", ref_id=p.id, project_code=code,
                          link=f"/project/{code}/p0-facts?view=contract",
                          title=f"授权书承诺 {due.isoformat()} 签回，尚未签回", due=due, urgent=due < today,
                          impact=1.0, situation="客户资料入口在授权书签回前关闭",
                          impact_text="签回前不能导入客户资料、回收自评、录入访谈纪要",
                          fields=[_field("due", "承诺签回日期", due.isoformat())]))
    return tasks


def _src_resign(c: Ctx) -> list[Task]:
    """六期 A248（总成 2.12 ④）：范围变更纳入后，已签的范围与计划确认单待补签，给项目经理；补签回即收卡。
    #2385：必签授权（授权与告知书）签回早于纳入的一并列出，全部补签回才收卡。"""
    from .scope_ripple import AUTH_DOC, auth_resign, ref, resign_due

    tasks: list[Task] = []
    for p in c.db.scalars(select(Project).where(Project.id.in_(c.managed))):
        scope = resign_due(c.db, p)
        ao, auths = auth_resign(c.db, p)
        if (o := scope or ao) is None:
            continue
        code = c.codes[p.id]
        docs = (["范围与计划确认单"] if scope else []) + ([AUTH_DOC] if auths else [])
        tasks.append(Task(kind="resign", ref_id=p.id, project_code=code, link=f"/project/{code}/n1-mat",   # = scope_ripple.RESIGN_SEG
                          title=f"补签{'、'.join(docs)}（范围变更 {ref(o)} 已纳入）", impact=1.0,
                          situation="范围基线已变，原签件不再覆盖现范围" + ("；关口 ① 条件被推翻" if scope else ""),
                          impact_text="出修订版或补充协议，外发登记、回收台账签回",
                          fields=[_field("change", "变更登记编号", ref(o)),
                                  _field("docs", "待补签", "、".join((["范围与计划确认单"] if scope else []) + auths))]))
    return tasks


def _src_meeting_return(c: Ctx) -> list[Task]:
    db, codes, managed = c.db, c.codes, c.managed
    tasks: list[Task] = []
    today = clock.today()
    from . import meeting_returns, meetings                   # issue 1342：会后固定回流材料逾期

    late_by: dict[tuple[int, int], list[dict]] = {}          # 一会一张卡，列逾期的材料
    projs = {p.id: p for p in db.scalars(select(Project).where(Project.id.in_(managed)))}
    for p, r in meeting_returns.overdue(db, list(projs.values()), today):
        late_by.setdefault((p.id, r["meeting"]), []).append(r)
    for (pid, mid), rs in late_by.items():
        code = codes[pid]
        kind = rs[0]["meeting_kind"]                          # A188（N-01）：落到这场会的“回收”页签；现场回收在 n2-run?tab=collect
        page, tab = ("n2-run", "collect") if kind == "onsite" else (meetings.page(kind), "back")   # issue 1595：回收并入现场调研
        tasks.append(Task(kind="meeting_return", ref_id=mid, project_code=code, link=f"/project/{code}/{page}?tab={tab}",
                          title=f"会后回流 {len(rs)} 项逾期：" + "、".join(r["name"] for r in rs)[:60],
                          due=date.fromisoformat(rs[0]["due"]), urgent=True, late=True, impact=1.0,
                          situation="会后固定回流材料过了截止未回流",
                          impact_text="回流齐了才算会议收口，逾期在驾驶舱“客户”灯标红",
                          fields=[_field("due", "截止", rs[0]["due"])]))
    return tasks


def _src_material_chase(c: Ctx) -> list[Task]:
    """issue 1681（E4）：资料台账约定日期为明天的、今天刚到期的，各出一张卡给项目经理，卡上带程序生成的催收文本；
    已登记“已发”的不出卡，补齐后自动消失。"""
    from . import materials

    today = clock.today()
    tasks: list[Task] = []
    for p in c.db.scalars(select(Project).where(Project.id.in_(c.managed)).order_by(Project.id)):
        got = materials.reminders(c.db, p, today)
        code = c.codes[p.id]
        for key, soon in (("soon", True), ("today", False)):
            rows = got[key]
            if not rows:
                continue
            names = "、".join(x["name"] for x in rows)
            due = today + timedelta(days=1) if soon else today
            tasks.append(Task(kind="material_chase", ref_id=p.id * 2 + (0 if soon else 1), project_code=code,
                              link=f"/project/{code}/n2-run?tab=collect",
                              title=(f"资料 {len(rows)} 项明天到约定日期：" if soon else f"资料 {len(rows)} 项今天到期未提供：")
                              + names[:60], due=due, urgent=not soon, late=not soon, impact=1.0,
                              situation="约定明天提供，提前一天提醒客户" if soon else "约定今天提供，客户还没提供",
                              impact_text="资料不齐，现场调研与分析关口不能收口",
                              fields=[_field("due", "约定日期", due.isoformat()),
                                      _field("text", "催收文本", materials.reminder_text(c.db, p, rows, soon))]))
    return tasks


def _src_meeting_reflow(c: Ctx) -> list[Task]:
    """六期 A222：会议行动项（负责人本人，可点回那一条，逾期冒泡）、会议待回流（项目经理）、需更新汇总（文件负责人）。"""
    from . import meeting_reflow as mr, meetings

    db, codes, managed, me = c.db, c.codes, c.managed, c.me
    today = clock.today()
    tasks: list[Task] = []
    for m, i in mr.open_actions(db, set(codes)):
        if i.owner != me:
            continue
        code, late, page = codes[m.project_id], bool(i.due_on and i.due_on < today), meetings.page(m.kind)
        tasks.append(Task(kind="meeting_action", ref_id=i.id, project_code=code,
                          link=f"/project/{code}/{page}?stage=post",   # 会议页“会后 · 回流预览”段（MeetingTabs 读 ?stage=）
                          title=f"{meetings.KINDS.get(m.kind, '会议')}行动项：{mr.text_of(i)[:40]}", due=i.due_on,
                          urgent=late, late=late, impact=1.0, situation="会上记下的行动项，回流后派给你",
                          impact_text="完成后在会议页标完成即收卡",
                          fields=[_field("due", "截止", i.due_on.isoformat() if i.due_on else "", not i.due_on)]))
    for m in mr.unreflowed(db, managed):
        code, page = codes[m.project_id], meetings.page(m.kind)
        tasks.append(Task(kind="meeting_reflow", ref_id=m.id, project_code=code,
                          link=f"/project/{code}/{page}?stage=post",
                          title=f"{meetings.KINDS.get(m.kind, '会议')}已确认，打标条目还没回流", impact=1.0,
                          urgent=bool(m.confirmed_at and aware(m.confirmed_at).date() < today - timedelta(days=1)),
                          situation="回流预览已按规则给出去向，核对后一键提交",
                          impact_text="提交前全景、回收台账、行动项、变更登记册、项目口径都不会更新"))
    for d, n in mr.stale_files(db, set(codes)):
        owner = mr.file_owner(db, d)
        if owner != me and not (not owner and d.project_id in managed):
            continue
        code = codes[d.project_id]
        tasks.append(Task(kind="reflow_stale", ref_id=d.id, project_code=code, link=f"/project/{code}/docs?d={d.code}",
                          title=f"{d.title}：会议回流后 {n} 段需更新", impact=1.0, count=1,
                          situation="会议回流改了项目全景，引用它的段落已标“需更新”",
                          impact_text="需更新的段落拦签署，改写后自动清除"))
    return tasks



def _src_retro_team(c: Ctx) -> list[Task]:
    db, user, codes, managed = c.db, c.user, c.codes, c.managed
    tasks: list[Task] = []
    from . import retro

    for pid in retro.team_pending(db, user, set(codes) - managed):
        code = codes[pid]
        tasks.append(Task(kind="retro_team", ref_id=pid, project_code=code, link=f"/project/{code}/n5-close?tab=retro",
                          title="结项复盘：补一条你的经验", impact=1.0,
                          situation="项目经理已填复盘三问，团队每人补一条，提交知识中心时一并去标识"))
    return tasks


def _src_expert_review(c: Ctx) -> list[Task]:
    db, user, roles, codes = c.db, c.user, c.roles, c.codes
    tasks: list[Task] = []
    from . import quality

    from . import configs, depth

    ds = list(db.scalars(select(Deliverable).where(Deliverable.status == "review",
                                                   Deliverable.project_id.in_(codes))))
    ids = sorted({d.project_id for d in ds})
    configs.prefetch(db, ids)                        # 档位一次取齐，深度交付以外的整项目跳过（免 N+1）
    deep = {pj.id: pj for pj in db.scalars(select(Project).where(Project.id.in_(ids)))
            if depth.get(db, pj) == "deep"}
    for d in ds:
        p = deep.get(d.project_id)
        if p is not None and quality.expert_refusal(db, p, d, user, roles) is None:
            code = codes[d.project_id]
            tasks.append(Task(kind="expert_review", ref_id=d.id, title=d.title, project_code=code,
                              link=f"/project/{code}/docs?d={d.code}", impact=2.0))
    return tasks


def _src_deliv_sample(c: Ctx) -> list[Task]:
    """六期 #1308：本人是成员的项目里，已签署、被抽中待审、本人可审（非起草 / 修改人）的交付件。"""
    db, user, roles, codes = c.db, c.user, c.roles, c.codes
    from ..models import SignOff
    from . import expert_sample

    ids = set(db.scalars(select(SignOff.deliverable_id).where(SignOff.action == expert_sample.PICK,
                                                              SignOff.project_id.in_(codes))))
    tasks: list[Task] = []
    for d in db.scalars(select(Deliverable).where(Deliverable.id.in_(ids)).order_by(Deliverable.id)) if ids else ():
        if expert_sample.refusal(db, d, user, roles) is None:
            code = codes[d.project_id]
            tasks.append(Task(kind="deliv_sample", ref_id=d.id, title=d.title, project_code=code,
                              link=f"/project/{code}/docs?d={d.code}", impact=1.0))
    return tasks


def _src_kb_review(c: Ctx) -> list[Task]:
    db, me, roles, routed = c.db, c.me, c.roles, c.routed
    tasks: list[Task] = []
    usage = _once(db, "usage", lambda: _live_usage(db))

    assigned = assigned_map(db) if KNOWLEDGE_EXPERT in roles else {}   # 四期 B44④：按专长派给别人的内容审核卡不进本人待办
    pools = {KNOWLEDGE_EXPERT: holders(db, KNOWLEDGE_EXPERT), KNOWLEDGE_ADMIN: holders(db, KNOWLEDGE_ADMIN)}
    routes = _once(db, ("in_review_routes", bool(assigned)), lambda: _review_routes(
        db, assigned, pools))             # #982：每条待审的作者、待办角色、轮转人与人无关，只算一次
    c.submitted = [v.submitted_at for v, *_ in routes]
    for v, authors, self_ok, todo in routes:
        mine = me in authors and not self_ok
        for role, need, who in todo:
            if need in roles:
                if role == "content" and assigned.get(v.id, me) != me:
                    continue                    # 四期 B44④：按专长派给别人的照旧不进本人待办
                if routed and who != me:        # A84：按人分派，不全员广播
                    continue
                other = "知识专家" if need == KNOWLEDGE_EXPERT else "知识管理员"
                tasks.append(_kb_task(_content_kind(v) if role == "content" else REVIEW_KIND[role], v, usage,
                                      f"你是作者，需另一位{other}处理" if mine else "", v.submitted_at))
    return tasks


def _src_kb_published(c: Ctx) -> list[Task]:
    db, me, routed = c.db, c.me, c.routed
    tasks: list[Task] = []
    usage = _once(db, "usage", lambda: _live_usage(db))
    from ..kb import approval_sample
    pools = {KNOWLEDGE_EXPERT: holders(db, KNOWLEDGE_EXPERT), KNOWLEDGE_ADMIN: holders(db, KNOWLEDGE_ADMIN)}
    for v, who in _once(db, "sample", lambda: [   # #982：轮转人与人无关，只算一次
            (v, pick(v.id, rv._authors(v) | approval_sample.approvers(v), pools[KNOWLEDGE_EXPERT]))  # B72：不派回采纳人
            for v in published_queue(db, "sample")]):
        if not routed or who == me:
            tasks.append(_kb_task("sample", v, usage,
                                  "你是作者，需另一位知识专家抽检" if me in rv._authors(v) else "", v.published_at))
    for v, who in _once(db, "recheck", lambda: [(v, recheck_assignee(v, pools[KNOWLEDGE_EXPERT])) for v in _recheck_queue(db)]):
        if not routed or who == me:
            tasks.append(_kb_task("recheck", v, usage,
                                  "你是作者，需另一位知识专家复查" if me in rv._authors(v) else "",
                                  v.recheck_at or v.published_at))
    return tasks


def _src_poison(c: Ctx) -> list[Task]:
    db, user, roles = c.db, c.user, c.roles
    tasks: list[Task] = []
    from ..kb import poison                             # 四期 B42：投毒处置卡，影响最高，置顶

    incs = _once(db, "poison", lambda: poison.open_incidents(db)) if roles & poison.VIEW_ROLES else []
    for p in poison.tasks(db, user, roles, incs):
        # A188（N-02，总成：投毒不单列页）：知识管理员落 知识运营 › 投毒处置，业务负责人落 质量事件 › 投毒处置
        link = (f"/kb/poison?id={p['ref_id']}" if KNOWLEDGE_ADMIN in roles
                else f"/quality-incidents?tab=poison&id={p['ref_id']}")
        tasks.append(Task(kind="poison", ref_id=p["ref_id"], title=p["title"], link=link, impact=5.0,
                          blocked=p["blocked"], created_ts=_ts(aware(p["created_at"]))))
    return tasks


def _src_client_overdue(c: Ctx) -> list[Task]:
    db = c.db
    tasks: list[Task] = []
    tasks += _client_overdue(db)
    return tasks


def _src_incident_contain(c: Ctx) -> list[Task]:
    db = c.db
    tasks: list[Task] = []
    from ..services import quality_incidents as qi

    for v in qi.contain_overdue(db):
        i = v.incident
        tasks.append(Task(kind="incident_contain", ref_id=i.id, title=f"质量事件 {v.no} {v.level} 遏制超时",
                          link=f"/quality-incidents?id={i.id}", project_code=i.project_code, impact=5.0,
                          created_ts=_ts(aware(i.created_at)), situation=qi.CATEGORIES.get(i.category, i.category),
                          impact_text="先遏制（冻结导出、下线条目、回滚 Agent 版本或降自主度），再走后续步骤"))
    return tasks


def _src_kb_gap(c: Ctx) -> list[Task]:
    db, user, roles = c.db, c.user, c.roles
    tasks: list[Task] = []
    from ..kb import gap_plan                           # 五期 B45：派给做过同类项目的人；超时 7 天知识管理员也看到

    shared = _SHARED.get() is not None
    for g in gap_plan.tasks(db, user, roles, _once(db, "open_gaps", lambda: gap_plan.open_assigned(db)) if shared else None):
        tasks.append(Task(kind="kb_gap", ref_id=g["ref_id"], title=g["title"], link=g["link"], act=g["act"],
                          impact=1.0 + g["stage"] + min(g["demand"], 3) * 0.5, situation=g["situation"],
                          created_ts=_ts(g["created_at"]), due=g["need_by"], urgent=g["stage"] > 0, late=g["stage"] > 0,
                          demand=g["demand"],
                          why=f"{g['demand']} 个在做或即将开工的项目要用" if g["demand"] else ""))
    return tasks


def _src_kb_cards(c: Ctx) -> list[Task]:
    db, me, routed = c.db, c.me, c.routed
    tasks: list[Task] = []
    from ..kb import demand_discovery

    experts = holders(db, KNOWLEDGE_EXPERT)
    from ..kb import golden_nominate, sign_calibration

    from ..kb import link_pool

    for d in _once(db, "kb_cards", lambda: [*demand_discovery.tasks(db), *sign_calibration.tasks(db),
                                            *link_pool.tasks(db), *golden_nominate.tasks(db)]):
        if routed and pick(d["ref_id"], set(), experts) != me:
            continue
        tasks.append(Task(kind=d["kind"], ref_id=d["ref_id"], title=d["title"], link=d["link"],
                          impact=1.0 + min(d["hits"], 6) * 0.25, created_ts=_ts(d["created_at"]),
                          count=d.get("count", 1),
                          why=(f"近期背离 {d['hits']} 次" if d["kind"] == "rule_calibration"
                               else f"同类 {d['hits']} 条挂不上" if d["kind"] == "ontology_change"
                               else f"近期同类检索零命中 {d['hits']} 次") if d["hits"] else ""))
    return tasks


def _src_trial(c: Ctx) -> list[Task]:
    db = c.db
    tasks: list[Task] = []
    from ..kb import trial_calibration

    for d in _once(db, "trial", lambda: trial_calibration.tasks(db)):
        tasks.append(Task(kind=d["kind"], ref_id=d["ref_id"], title=d["title"], link=d["link"],
                          impact=1.0 + min(d["hits"], 6) * 0.25, why=f"试写偏差 {d['hits']} 格" if d["hits"] else ""))
    return tasks


def _src_kb_purchase(c: Ctx) -> list[Task]:
    db = c.db
    tasks: list[Task] = []
    from ..kb import gap_purchase

    for d in _once(db, "kb_purchase", lambda: gap_purchase.tasks(db)):
        tasks.append(Task(kind=d["kind"], ref_id=d["ref_id"], title=d["title"], link=d["link"], due=d["due"],
                          impact=1.0 + min(d["hits"], 4) * 0.5, created_ts=_ts(d["created_at"]),
                          supplement=gap_purchase.IMPACT, demand=d["hits"],
                          why=f"{d['hits']} 个在做或即将开工的项目要用" if d["hits"] else ""))
    return tasks


def _src_tpl_approval(c: Ctx) -> list[Task]:
    db, me = c.db, c.me
    tasks: list[Task] = []
    from . import doc_templates

    task_store.note({doc_templates.TASKS_DEP})      # 索引在对象存储，不是表：上传、审批时 bump 这个名字
    for d in _once(db, "tpl_approval", doc_templates.approval_tasks):
        if d["uploaded_by"] == me:
            continue
        tasks.append(Task(kind=d["kind"], ref_id=d["ref_id"], title=d["title"], link=d["link"], impact=1.0,
                          created_ts=_ts(datetime.fromisoformat(d["uploaded_at"])) if d["uploaded_at"] else 0.0,
                          why="批准后导出才用新版"))
    return tasks


def _src_tpl_layout(c: Ctx) -> list[Task]:
    """#1586 总成 6.10、A12：版式认可卡给知识专家，作者（上传人、审核人）不出卡。"""
    db, me = c.db, c.me
    from . import doc_templates

    task_store.note({doc_templates.TASKS_DEP})
    return [Task(kind=d["kind"], ref_id=d["ref_id"], title=d["title"], link=d["link"], impact=1.0,
                 created_ts=_ts(datetime.fromisoformat(d["uploaded_at"])) if d["uploaded_at"] else 0.0,
                 why="认可后才交业务负责人批，批准前旧版继续用")
            for d in _once(db, "tpl_layout", doc_templates.layout_tasks) if me not in d["authors"]]


def _src_quarter(c: Ctx) -> list[Task]:
    db = c.db
    tasks: list[Task] = []
    from ..services import quarter_review

    for d in _once(db, "quarter", lambda: quarter_review.tasks(db)):
        tasks.append(Task(kind=d["kind"], ref_id=d["ref_id"], title=d["title"], link=d["link"], impact=1.0,
                          due=d["due"], why="季度评审要负责人写结论"))
    return tasks


def _src_signoff(c: Ctx) -> list[Task]:
    db, me, routed = c.db, c.me, c.routed
    tasks: list[Task] = []
    from ..kb import expert_signoff

    for d in _once(db, "signoff", lambda: expert_signoff.tasks(db, holders(db, KNOWLEDGE_EXPERT))):
        if routed and d["assignee"] != me:
            continue
        tasks.append(Task(kind=d["kind"], ref_id=d["ref_id"], title=d["title"], link=d["link"], count=d["count"],
                          impact=1.0, why="认可后槽位才计入知识健康口径" if d["kind"] == "slot_signoff"
                          else "统一域是知识健康热力图的行"))
    return tasks


def _src_extraction(c: Ctx) -> list[Task]:
    db, user = c.db, c.user
    tasks: list[Task] = []
    from . import extraction_trigger, revision_mining, silent_mining

    if revision_mining.enabled():
        for q in extraction_trigger.mine(db, user):
            silent = bool(q["candidate"]) and silent_mining.enabled()
            tasks.append(Task(kind="extraction", ref_id=q["id"], title=f"{q['signal_name']}：{q['topic']}",
                              link=f"/my-tasks?extraction={q['id']}", impact=1.0 + min(q["projects"] or 0, 3) * 0.5,
                              act="去认可" if silent else "去回答",
                              situation="候选做法待认可" if silent else "萃取题待回答",
                              grp="approve" if silent else "material", ktype="认可" if silent else "补经验",
                              draft="Agent 已起草候选做法" if silent else "Agent 已列萃取题",
                              why=f"{q['projects']} 个项目里出现过同一信号" if q["projects"] else "",
                              created_ts=_ts(q["asked_at"])))
    return tasks


def _src_interview(c: Ctx) -> list[Task]:
    db, user = c.db, c.user
    tasks: list[Task] = []
    from . import interview                             # 六期 B49④：萃取访谈预约进受访人与知识专家的“我的任务”

    if interview.enabled():
        for iv in interview.mine(db, user):
            confirm = iv["role"] == "interviewee" and iv["status"] == "transcribed"
            tasks.append(Task(kind="interview", ref_id=iv["id"], title=f"萃取访谈（{iv['product']}）：{iv['topic']}",
                              link=f"/my-tasks?interview={iv['id']}", impact=2.0,
                              act="确认转写稿" if confirm else "上传转写稿" if iv["role"] == "expert" else "看提纲",
                              situation=("转写稿已上传，确认后才拆条目进审核" if confirm
                                         else f"预约 {iv['scheduled_on']}，"
                                         + ("访谈后上传转写稿" if iv["role"] == "expert" else "按提纲准备约 15 分钟")),
                              due=iv["scheduled_on"]))
    return tasks


def _src_ask_now(c: Ctx) -> list[Task]:
    db, user = c.db, c.user
    tasks: list[Task] = []
    from . import ask_now                               # 六期 B49②：签署、结项、没按推荐选后的一句话补经验（负责人 12-08 改为任务卡，不弹窗）

    for a in ask_now.mine(db, user):
        tasks.append(Task(kind="ask_now", ref_id=a["id"], title=a["question"], link=f"/my-tasks?ask={a['id']}",
                          impact=0.5, situation=f"{a['trigger_name']}后 · 选一个选项即可，也可以跳过",
                          why="同类情况汇总后由知识专家认可才成为公司做法", due=a["due"],
                          created_ts=_ts(a["created_at"])))
    return tasks


def _src_intake_fields(c: Ctx) -> list[Task]:
    db, me = c.db, c.me
    tasks: list[Task] = []
    from ..kb import intake_draft                       # #746：本人投料的自动起草草稿待补来源字段（任何上传人）

    for uid, missing, at in (_once(db, "drafts", lambda: intake_draft.pending_by_user(db)).get(me, [])
                             if _SHARED.get() is not None else intake_draft.pending_uploads(db, me)):
        tasks.append(Task(kind="intake_fields", ref_id=uid, title="投料草稿待补来源字段", link=f"/kb/intake?fill={uid}",
                          situation=f"自动起草的草稿缺{'、'.join(missing)}，补齐后才能提交审核",
                          created_ts=_ts(at)))
    return tasks


def _src_deid(c: Ctx) -> list[Task]:
    db, me, roles = c.db, c.me, c.roles
    tasks: list[Task] = []
    from ..kb import deid_flow                         # 六期 B62：涉及客户/机构的例外，管理员通过后转负责人批准

    owner_q = _once(db, "owner_q", lambda: deid_flow.owner_pending_ids(db)) if roles & {KNOWLEDGE_ADMIN, PROJECT_LEAD} else set()
    if PROJECT_LEAD in roles and owner_q:
        ups = list(db.scalars(select(KbUpload).where(KbUpload.id.in_(owner_q), KbUpload.status == "deid_pending")))
        reps = deid_flow.latest_reports(db, [u.id for u in ups])
        for u in ups:
            rep = reps.get(u.id)
            tasks.append(Task(kind="deid", ref_id=u.id, title="上传：去标识例外涉及客户，待批准",
                              link=f"/kb/intake?id={u.id}", impact=1.0, created_ts=_ts(u.created_at),
                              blocked="你是上传者或已确认的知识管理员，需另一位业务负责人批准"
                              if me in (u.uploaded_by, rep.reviewed_by if rep else "") else ""))
    lead_q = _once(db, "deid_to_lead", lambda: deid_flow.to_lead_ids(db)) if PROJECT_LEAD in roles else set()
    if lead_q:                                          # #969 AD33：无第二位知识管理员，转负责人确认
        ups = list(db.scalars(select(KbUpload).where(KbUpload.id.in_(lead_q))))
        reps = deid_flow.latest_reports(db, [u.id for u in ups])
        for u in ups:
            tasks.append(Task(kind="deid", ref_id=u.id, title="上传：去标识待确认（无其他知识管理员）",
                              link=f"/kb/intake?id={u.id}", impact=1.0, created_ts=_ts(u.created_at),
                              situation=deid_flow.pending_reason(u, reps.get(u.id)),
                              blocked="你是上传者，需另一位业务负责人确认" if u.uploaded_by == me else ""))
    if KNOWLEDGE_ADMIN in roles:
        def _deid_admin() -> list[tuple[KbUpload, str]]:
            ups = list(db.scalars(select(KbUpload).where(KbUpload.status == "deid_pending", KbUpload.id.not_in(owner_q))))
            reps = deid_flow.latest_reports(db, [u.id for u in ups])
            return [(u, deid_flow.pending_reason(u, reps.get(u.id))) for u in ups]

        deid_q = _once(db, "deid_admin", _deid_admin)
        for u, reason in deid_q:
            tasks.append(Task(kind="deid", ref_id=u.id, title="上传：去标识待确认", link=f"/kb/intake?id={u.id}",
                              impact=1.0, created_ts=_ts(u.created_at),     # #906：卡上写明为什么没自动通过
                              situation=reason,
                              blocked="你是上传者，需另一位知识管理员确认" if u.uploaded_by == me else ""))
    return tasks


def _src_kb_admin(c: Ctx) -> list[Task]:
    db, me, routed = c.db, c.me, c.routed
    tasks: list[Task] = []
    from ..models import KbAlarm

    from ..kb import link_pool                     # 六期 B64：待挂载池只出一张汇总卡，派给一位知识管理员

    lp = _once(db, "link_pool", lambda: link_pool.summary(db))
    if lp["count"] and (not routed or pick(0, set(), holders(db, KNOWLEDGE_ADMIN)) == me):
        tasks.append(Task(kind="link_pool", ref_id=0, title=f"待挂载池 {lp['count']} 条待确认挂哪些控制项",
                          link=link_pool.LOW_LINK, impact=1.0 + min(lp["count"], 20) * 0.05,   # #1234 K2 ②：确认低置信标签卡内处理
                          created_ts=_ts(lp["oldest"])))
    for c in _once(db, "ontology_check", lambda: link_pool.checks(db)):    # #1264：本体变更待核对，派给作者以外的一位知识管理员
        ref = link_pool._ref(c["checkpoint"])
        if routed and pick(ref, {c["author"]}, holders(db, KNOWLEDGE_ADMIN)) != me:
            continue
        tasks.append(Task(kind="ontology_check", ref_id=ref, title=f"本体变更待核对：{c['checkpoint']}（{c['product']} · {c['control']}）",
                          link=link_pool.CHECK_LINK.format(ref=c["checkpoint"]), impact=1.0,
                          blocked="作者不能自审，请由另一位知识管理员核对" if c["author"] == me else ""))
    tasks.extend(_source_confirm(db, holders(db, KNOWLEDGE_ADMIN), me, routed))
    from ..kb import cite_archive                  # #1150 D24：归档候选只出一张批卡，派给一位知识管理员

    arc = _once(db, "kb_archive", lambda: cite_archive.candidate_count(db))   # #1403：只要条数
    if arc and (not routed or pick(0, set(), holders(db, KNOWLEDGE_ADMIN)) == me):
        tasks.append(Task(kind="kb_archive", ref_id=0, title=f"归档候选 {arc} 条待确认",
                          link="/kb/gaps?kind=archive", impact=1.0))
    from ..kb import ingest_run                    # #1249：入库流水线例外清单只出一张汇总卡，派给一位知识管理员

    exc = _once(db, "ingest_exception", lambda: ingest_run.exceptions(db))
    if exc and (not routed or pick(0, set(), holders(db, KNOWLEDGE_ADMIN)) == me):
        by = Counter(r["label"] for r in exc)
        tasks.append(Task(kind="ingest_exception", ref_id=0, title=f"入库例外 {len(exc)} 项待处理",
                          link="/kb/card/version", impact=1.0 + min(len(exc), 20) * 0.05,
                          situation="、".join(f"{k} {n}" for k, n in by.most_common())))
    for a in _once(db, "kb_alarm", lambda: list(db.scalars(select(KbAlarm).where(KbAlarm.status == "open")))):
        tasks.append(Task(kind="kb_alarm", ref_id=a.id, title=_alarm_title(a),
                          link=f"/kb/sources?alarm={a.id}", impact=1.0, created_ts=_ts(a.created_at)))
    from ..kb import gap_pool                      # #1907 AC-kact-06：整包拒收的下发包，卡点进来直达下发包那一行

    for p in _once(db, "kb_pack", lambda: gap_pool.rejected_open(db)):
        tasks.append(Task(kind="kb_pack", ref_id=p.id, title=f"下发包 {p.code} 整包拒收 · {p.problems} 处问题",
                          link=f"/kb/sources?pack={p.code}", impact=1.0, created_ts=_ts(p.returned_at or p.created_at)))
    return tasks


def _alarm_title(a: Any) -> str:
    """issue 1976：自动发布暂停 / 已恢复卡与入库报警共用 kb_alarms，标题按类别写。"""
    c = a.counts or {}
    if a.kind.startswith("pause_"):
        return f"自动发布暂停（{c.get('label', '')}）：最近 {c.get('checked', 0)} 次抽检不通过 {c.get('failed', 0)} 次"
    if a.kind.startswith("resume_"):
        return f"自动发布已恢复（{c.get('label', '')}）：抽检回到阈值内"
    return f"入库报警 #{a.id}（{a.count} 批）"


def _src_gateway_queue(c: Ctx) -> list[Task]:
    tasks: list[Task] = []
    tasks.extend(_gateway_queue())
    return tasks


def _src_backup_overdue(c: Ctx) -> list[Task]:
    db = c.db
    tasks: list[Task] = []
    tasks.extend(_backup_overdue(db))               # #1152 D39：备份超时，下一次备份成功后卡自动消失
    return tasks


def _src_kb_overdue(c: Ctx) -> list[Task]:
    db = c.db
    tasks: list[Task] = []
    tasks.extend(_once(db, "kb_overdue", lambda: _kb_overdue(db, _utcnow(), c.submitted)))
    return tasks


def _src_audit_chain(c: Ctx) -> list[Task]:
    db = c.db
    tasks: list[Task] = []
    tasks.extend(_audit_chain(db))
    return tasks


def _src_lead_cards(c: Ctx) -> list[Task]:
    db, me = c.db, c.me
    tasks: list[Task] = []
    for d in db.scalars(select(ProjectDeletion).where(ProjectDeletion.status == "pending")
                        .options(selectinload(ProjectDeletion.project))):
        tasks.append(Task(kind="deletion", ref_id=d.id, title=f"删除终确认：{d.project.code}", project_code=d.project.code,
                          link=f"/deletions?id={d.id}", impact=1.0, created_ts=_ts(d.requested_at),
                          blocked="你是发起人，需另一位业务负责人确认" if d.requested_by == me else ""))
    from ..services import rule_set                # 六期 C2：负责人审批卡（规则与阈值、运行层敏感项）

    for c in rule_set.pending_cards(db):
        tasks.append(Task(kind="approval", ref_id=c["id"], title=f"{c['title']} #{c['id']}",
                          link=f"/settings/rules?approval={c['id']}", impact=1.0, created_ts=_ts(c["created_at"]),
                          blocked="你是发起人，需另一位业务负责人审批" if c["requested_by"] == me else ""))
    return tasks


def _src_early_start(c: Ctx) -> list[Task]:
    db, user = c.db, c.user
    tasks: list[Task] = []
    from .intake import pending_early_starts

    for x in pending_early_starts(db, user):
        if x["approved"]:
            continue                                # 已确认、只是合同超期的，在组合看板提示，不再出确认卡
        tasks.append(Task(kind="early_start", ref_id=x["id"], project_code=x["code"],
                          title=f"{x['code']} 合同未签先行启动，第 {x['days']} 天待确认",
                          link=f"/my-tasks?focus=early_start:{x['id']}", impact=1.0 + bool(x["overdue"]),
                          urgent=True, late=bool(x["overdue"]), situation="合同未签，已投入人力",
                          impact_text="确认前项目不收客户资料；不签约则已投工时无法收回（商务风险）"))
    return tasks


def _src_kb_tradeoff(c: Ctx) -> list[Task]:
    db, user = c.db, c.user
    tasks: list[Task] = []
    from . import depth

    for x in depth.pending(db, user):
        tasks.append(Task(kind="kb_tradeoff", ref_id=x["id"], project_code=x["code"],
                          title=f"{x['code']} {x['blocked']} 章知识不能写，是否等补齐",
                          link=f"/my-tasks?focus=kb_tradeoff:{x['id']}", impact=1.0 + bool(x["late"]),
                          late=bool(x["late"]), created_ts=_ts(datetime.fromisoformat(x["since"]) if x["since"] else None),
                          situation="预计补齐" + (f"日期 {x['expected_by']}" if x["expected_by"] else "日期未排")
                                    + (f"；项目经理补充 {len(x['notes'])} 条意见" if x["notes"] else ""),
                          impact_text="不拦立项；等补齐则这几章补齐后再写，不等则由顾问凭经验勉强写"))
    return tasks

SOURCES: tuple[Source, ...] = (
    Source("confirmation", _src_confirmation, {"confirmation"}, lambda c: bool(c.codes)),
    Source("selfeval", _src_selfeval, {"selfeval"}, lambda c: bool(c.codes)),
    Source("deliverable_review", _src_deliverable_review, {"deliverable_review"}, lambda c: bool(c.managed)),
    Source("run_delay", _src_run_delay, {"run_delay"}, lambda c: bool(c.managed)),
    Source("client_request", _src_client_request, {"client_request"}, lambda c: bool(c.managed)),
    Source("auth_signback", _src_auth_signback, {"auth_signback"}, lambda c: bool(c.managed)),
    Source("resign", _src_resign, {"resign"}, lambda c: bool(c.managed)),
    Source("meeting_return", _src_meeting_return, {"meeting_return"}, lambda c: bool(c.managed)),
    Source("material_chase", _src_material_chase, {"material_chase"}, lambda c: bool(c.managed)),
    Source("meeting_reflow", _src_meeting_reflow, {"meeting_action", "meeting_reflow", "reflow_stale"},
           lambda c: bool(c.codes)),
    Source("retro_team", _src_retro_team, {"retro_team"}, lambda c: bool(c.codes)),
    Source("expert_review", _src_expert_review, {"expert_review"}, lambda c: bool(c.codes and KNOWLEDGE_EXPERT in c.roles)),
    Source("deliv_sample", _src_deliv_sample, {"deliv_sample"}, lambda c: bool(c.codes and KNOWLEDGE_EXPERT in c.roles)),
    Source("kb_review", _src_kb_review, {*CONTENT_KINDS, "kb_compliance"}, lambda c: bool(c.roles & rv.KNOWLEDGE_ROLES)),
    Source("kb_published", _src_kb_published, {"sample", "recheck"}, lambda c: bool(KNOWLEDGE_EXPERT in c.roles)),
    Source("poison", _src_poison, {"poison"}, None),
    Source("client_overdue", _src_client_overdue, {"client_overdue"}, lambda c: bool(PROJECT_LEAD in c.roles)),
    Source("incident_contain", _src_incident_contain, {"incident_contain"}, lambda c: bool(PROJECT_LEAD in c.roles)),
    Source("kb_gap", _src_kb_gap, {"kb_gap"}, None),
    Source("kb_cards", _src_kb_cards, None, lambda c: bool(KNOWLEDGE_EXPERT in c.roles)),
    Source("trial", _src_trial, None, lambda c: bool(PROJECT_LEAD in c.roles)),
    Source("kb_purchase", _src_kb_purchase, None, lambda c: bool(PROJECT_LEAD in c.roles)),
    Source("tpl_approval", _src_tpl_approval, None, lambda c: bool(PROJECT_LEAD in c.roles)),
    Source("tpl_layout", _src_tpl_layout, None, lambda c: bool(KNOWLEDGE_EXPERT in c.roles)),
    Source("quarter", _src_quarter, None, lambda c: bool(PROJECT_LEAD in c.roles)),
    Source("signoff", _src_signoff, None, lambda c: bool(KNOWLEDGE_EXPERT in c.roles)),
    Source("extraction", _src_extraction, {"extraction"}, lambda c: bool(KNOWLEDGE_EXPERT in c.roles)),
    Source("interview", _src_interview, {"interview"}, None),
    Source("ask_now", _src_ask_now, {"ask_now"}, None),
    Source("intake_fields", _src_intake_fields, {"intake_fields"}, None),
    Source("deid", _src_deid, {"deid"}, None),
    Source("kb_admin", _src_kb_admin, {"link_pool", "ontology_check", "source_confirm", "kb_archive", "ingest_exception", "kb_alarm", "kb_pack"}, lambda c: bool(KNOWLEDGE_ADMIN in c.roles)),
    Source("gateway_queue", _src_gateway_queue, {"gateway_queue"}, lambda c: bool(SYS_ADMIN in c.roles), live=True),
    Source("ops_alert", lambda c: _ops_alert(), {"ops_alert"}, lambda c: bool(SYS_ADMIN in c.roles), live=True),
    Source("model_down", lambda c: _model_down(c.db), {"model_down"}, lambda c: bool(SYS_ADMIN in c.roles), live=True),
    Source("model_expired", lambda c: _model_expired(c.db, c.me), {"model_expired"}, None),
    # 走查 C5：读后台任务结果现算（jobs 不记表版本号，不进待办表）
    Source("kb_recheck", lambda c: _kb_recheck(c.db, c.me), {"kb_recheck"}, None, live=True),
    Source("backup_overdue", _src_backup_overdue, {"backup_overdue"}, lambda c: bool(SYS_ADMIN in c.roles)),
    Source("kb_overdue", _src_kb_overdue, {"kb_overdue"}, lambda c: bool(PROJECT_LEAD in c.roles)),
    Source("audit_chain", _src_audit_chain, {"audit_chain"}, lambda c: bool(PROJECT_LEAD in c.roles)),
    Source("lead_cards", _src_lead_cards, {"deletion", "approval"}, lambda c: bool(PROJECT_LEAD in c.roles)),
    Source("early_start", _src_early_start, {"early_start"}, lambda c: bool(PROJECT_LEAD in c.roles)),
    Source("kb_tradeoff", _src_kb_tradeoff, {"kb_tradeoff"}, lambda c: bool(PROJECT_LEAD in c.roles)),
)


def _gateway_queue() -> list[Task]:
    """总成 2.3“网关排队超过阈值”：本进程网关排队数达到 LLM_QUEUE_ALERT，或最久的已等 LLM_QUEUE_ALERT_SECONDS 秒。"""
    from ..services import gateway

    st = get_settings()
    waiting, oldest = gateway.queue_state()
    if not waiting or (waiting < st.llm_queue_alert and oldest < st.llm_queue_alert_seconds):
        return []
    wait = f"{int(oldest // 60)} 分钟" if oldest >= 60 else f"{int(oldest)} 秒"
    return [Task(kind="gateway_queue", ref_id=0, title=f"网关排队 {waiting} 个模型调用，最久已等 {wait}",
                 link="/kb/card/setting", impact=1.0 + min(waiting, 50) * 0.02, urgent=True,   # #1234 K2 ②：卡内改模型绑定
                 situation=f"排队 {waiting} 个（阈值 {st.llm_queue_alert}），最久已等 {wait}"
                           f"（阈值 {st.llm_queue_alert_seconds} 秒）；对话优先，交付链和知识后台在等",
                 supplement="看模型可用性和并发上限 LLM_MAX_CONCURRENCY；排队恢复正常后这张卡自动消失")]


_PROM_CACHE: dict[str, tuple[float, list[dict]]] = {}
PROM_TTL = 60          # 秒：Prometheus 连不上时收件箱每分钟最多等一次 3 秒超时
P95_MIN_COUNT = 20     # 一小时请求不足 20 个不判 p95 告警（偶发慢请求不出卡）


def _prom_firing(url: str) -> list[dict]:
    import time

    from ..api.admin import prometheus_alerts

    hit = _PROM_CACHE.get(url)
    if hit and time.monotonic() - hit[0] < PROM_TTL:
        return hit[1]
    try:
        rows = prometheus_alerts(url)
    except Exception:  # noqa: BLE001  连不上不影响收件箱，运行状况页会显示原因
        rows = []
    _PROM_CACHE[url] = (time.monotonic(), rows)
    return rows


def _ops_alert() -> list[Task]:
    """六期 #2450（v10 4480）：运行告警卡给系统管理员——本进程最近一小时接口 p95 超告警线，
    及 Prometheus 正在触发的告警（配了 PROMETHEUS_URL 才查）；只有告警名、级别、说明与毫秒数，恢复后自动消失。"""
    from ..core import metrics

    st = get_settings()
    tasks: list[Task] = []
    last = metrics.api_p95()[-1]
    if last["count"] >= P95_MIN_COUNT and last["ms"] > st.api_p95_alert_ms:
        tasks.append(Task(kind="ops_alert", ref_id=0, title="告警 · 接口 p95 超阈值", link="/admin/status",
                          impact=1.5, urgent=True,
                          situation=f"{last['hour']} 起这一小时 p95 {last['ms']} 毫秒（告警线 {st.api_p95_alert_ms}），"
                                    f"共 {last['count']} 个请求",
                          supplement="看运行状况页的接口 p95 趋势、模型可用性与后台任务；回落后这张卡自动消失"))
    for i, a in enumerate(_prom_firing(st.prometheus_url) if st.prometheus_url else [], start=1):
        tasks.append(Task(kind="ops_alert", ref_id=i, title=f"告警 · {a['name']}", link="/admin/status",
                          impact=2.0 if a["severity"] == "critical" else 1.2, urgent=True,
                          situation=f"{a['summary'] or '监控正在触发'}（级别 {a['severity'] or '未标'}，起于 {a['active_at'] or '未知'}）",
                          supplement="按运维手册处置；监控不再触发后这张卡自动消失"))
    return tasks


def _model_down(db: Session) -> list[Task]:
    """总成附录 F.3：模型不可用期间给系统管理员一张卡（每次故障只一张，恢复后自动消失）。"""
    from ..services import gateway

    if not (gateway.unavailable() or jobs.outage_waiting(db)):
        return []
    n = db.scalar(select(func.count()).select_from(Job).where(Job.status == jobs.QUEUED,
                                                              Job.last_error == jobs.OUTAGE_WAIT)) or 0
    return [Task(kind="model_down", ref_id=0, title="模型暂不可用", link="/admin/status", impact=2.0, urgent=True,
                 situation=f"网关判模型不可用（健康检查失败或连续超时）；已排队 {n} 项，恢复后按先后自动继续",
                 supplement="查私有化模型服务与网关配置；平台不切换到任何外部服务。恢复后这张卡自动消失")]


def _model_expired(db: Session, me: str) -> list[Task]:
    """总成附录 F.3：本人发起的用模型任务等满 24 小时转失败 → 例外卡“重新提交 / 改为手写”。"""
    return [Task(kind="model_expired", ref_id=j.id, title="排队等模型超过 24 小时，未完成", link="",
                 project_code=j.project_code, impact=1.0, urgent=True, created_ts=_ts(j.created_at),
                 act="重新提交 / 改为手写",
                 situation="模型持续不可用，这项 Agent 工作已停止排队",
                 supplement="重新提交：按原内容再排队 24 小时；改为手写：自己完成，这张卡消失")
            for j in _once(db, "model_expired", lambda: _expired_by_user(db)).get(me[:64], [])]


def _kb_recheck(db: Session, me: str) -> list[Task]:
    """走查 C5（总成第四节“完成”）：知识卡等格子重算变好才关——本人认可 / 通过后单格重算没变好的，卡回到待处理并写明原因。"""
    from ..kb import cell_recheck, gap_plan
    from ..kb.link_pool import LOW_LINK

    out = []
    for j, p in _once(db, "kb_recheck", lambda: cell_recheck.returned_by_user(db)).get(me[:64], []):
        reason = str(p.get("reason") or "none")
        act, text = gap_plan.NEXT.get(reason, gap_plan.NEXT["none"])
        link = LOW_LINK if reason == "notfound" else f"/kb/card/version?version={int(p.get('version') or 0)}"
        out.append(Task(kind="kb_recheck", ref_id=j.id, title=f"{p.get('doc') or '条目'} 认可后格子没变好", link=link,
                        impact=1.0, created_ts=_ts(j.finished_at), act=act,
                        situation=f"认可后只重算了受影响检查点的格子，仍{rc_reason(reason)}：{text}",
                        supplement="之后再认可或补料让格子变好，这张卡自动收"))
    return out


def rc_reason(code: str) -> str:
    from ..kb.reconcile import REASONS

    return REASONS.get(code, REASONS["none"])


def _expired_by_user(db: Session) -> dict[str, list[Job]]:
    """取舍卡逐位专家收集时只读一次（#1403 不随人数增长）。"""
    out: dict[str, list[Job]] = {}
    for j in jobs.expired_all(db):
        out.setdefault(j.created_by, []).append(j)
    return out


def _backup_overdue(db: Session) -> list[Task]:
    """#1152 D39 备份失败例外卡：备份脚本失败时不留成功审计，超过 26 小时没有 backup.create 就出卡。"""
    from ..services import ops

    st = _once(db, "backup_state", lambda: ops.backup_state(db))
    if not st["overdue"]:
        return []
    last = st["last_success"]
    when = f"最近一次成功是 {beijing(last):%m-%d %H:%M}" if last else "平台还没有成功备份过"
    return [Task(kind="backup_overdue", ref_id=0, title=f"超过 {st['stale_hours']} 小时没有成功备份",
                 link="/admin/status", impact=2.0, urgent=True, created_ts=_ts(last),
                 situation=f"{when}（北京时间）；数据库、知识区与对象存储都没有新的备份",
                 supplement="按运维手册查 scripts/backup.sh 的定时任务与日志，手动补跑一次；"
                            "下一次备份成功后这张卡自动消失")]


def _audit_chain(db: Session) -> list[Task]:
    """审计哈希链最近一次校验失败（worker 每小时或审计员手动）：推卡给业务负责人，请其指定调查人、决定是否通报。"""
    row = _once(db, "audit_chain", lambda: audit.chain_alert(db))
    if row is None:
        return []
    d = json.loads(row.detail or "{}")
    where = f"第 {d['error_id']} 条记录起对不上" if d.get("error_id") else "链头或创世记录对不上"
    return [Task(kind="audit_chain", ref_id=row.id, title=f"审计哈希链校验失败：{where}", link="", impact=2.0, urgent=True, created_ts=_ts(row.at),
                 situation=f"{row.at:%m-%d %H:%M} 校验发现审计记录可能被改动、删除或插入",
                 supplement="请指定调查人，并决定是否通报；安全审计员在审计日志页可复核，"
                            "下一次校验通过（例如从备份恢复后）这张卡自动消失")]


GROUP_STAGE = {1: "已提醒", 2: "已升级"}


def group(db: Session, only: str | None = None) -> list[dict]:
    """五期 A64③“全组”：知识侧同一批待办的全组表（25 号示意“知识工作队列 · 全组”），供知识专家 / 管理员看派给谁、
    卡在哪；只读，不含正文。待审（内容 / 合规）、抽检、复审、派出的萃取题和征集卡；按排序值（紧迫度 ÷ 预估工时）排，同值先来的在前。"""
    with shared_reads():                               # #1403：待审版本与派单结果只读一次
        return _group(db, only)


def _group(db: Session, only: str | None = None) -> list[dict]:
    from ..kb import gap_plan

    usage = _once(db, "usage", lambda: _live_usage(db))
    assigned = assigned_map(db)
    pools = {KNOWLEDGE_EXPERT: holders(db, KNOWLEDGE_EXPERT), KNOWLEDGE_ADMIN: holders(db, KNOWLEDGE_ADMIN)}
    rows: list[tuple[Task, str, int]] = []

    def want(*ks: str) -> bool:                        # locate 只算本类（六期 A195）
        return only is None or only in ks

    for v in in_review(db) if want(*CONTENT_KINDS, "kb_compliance") else ():
        done = {r.review_role for r in v.reviews if r.decision == "approve"}
        for role, need in rv.ROLE_OF.items():
            if role in rv.required_roles(v) and role not in done:
                who = (assigned.get(v.id) if role == "content" else "") or pick(v.id, rv._authors(v), pools[need])
                kind = _content_kind(v) if role == "content" else REVIEW_KIND[role]   # 与“我的”同口径
                rows.append((_kb_task(kind, v, usage, "", v.submitted_at, False), who, 0))
    for v in published_queue(db, "sample") if want("sample") else ():
        rows.append((_kb_task("sample", v, usage, "", v.published_at, False), pick(v.id, rv._authors(v),
                                                                               pools[KNOWLEDGE_EXPERT]), 0))
    for v in published_queue(db, "recheck") if want("recheck") else ():
        rows.append((_kb_task("recheck", v, usage, "", v.recheck_at or v.published_at, False),
                     recheck_assignee(v, pools[KNOWLEDGE_EXPERT]), 0))
    for g in db.scalars(select(KbGap).where(KbGap.status == "open", KbGap.route.in_(gap_plan.ASSIGNED))) if want("kb_gap") else ():
        at = aware(g.routed_at) or aware(g.opened_at)
        rows.append((Task(kind="kb_gap", ref_id=g.id, title=f"{gap_plan.ROUTES[g.route]}：{g.gap_key}",
                          link=f"/kb/intake?gap={g.id}", impact=1.0 + g.remind_stage + min(g.demand or 0, 3) * 0.5,
                          created_ts=_ts(at)), g.assignee, g.remind_stage))
    now = datetime.now().timestamp()
    rank([t for t, _, _ in rows], weights())             # 六期 F2（F03）：全组与“我的”同一排序口径，紧迫度 ÷ 预估工时
    rows.sort(key=lambda r: (-r[0].priority, r[0].created_ts))
    return [{"kind": t.kind, "kind_name": KINDS.get(t.kind, t.kind), "ref_id": t.ref_id, "title": t.title,
             "link": t.link, "assignee": who, "impact": t.impact, "priority": t.priority, "overdue": GROUP_STAGE.get(stage, ""),
             "days": int((now - t.created_ts) // 86400) if t.created_ts else 0} for t, who, stage in rows]


def locate(db: Session, kind: str, ref_id: int) -> dict:
    """六期 F2（F10）：一张卡不在本人清单里时，告诉他在谁那里。只查知识侧全组队列（派给谁），给显示名，不给内容；
    项目卡不外露（非成员看不到项目），一律答“已处理或不在你的待办里”。"""
    if kind in KNOWLEDGE_KINDS:
        for r in group(db, kind):                      # 六期 A195：只算本类
            if r["kind"] == kind and r["ref_id"] == ref_id:
                u = db.scalar(select(User).where(User.username == r["assignee"])) if r["assignee"] else None
                who = (u.display_name or u.username) if u else ""
                return {"state": "other", "who": who or "知识专家 / 知识管理员（任一人可办）", "title": r["title"]}
    return {"state": "none", "who": "", "title": ""}


def _delays(db: Session, managed: set[int], codes: dict[int, str]) -> list[Task]:
    """交付链延迟卡（A29）：本人当项目经理的项目里，AI 在写的一步超过预计用时 2 倍。只给步骤名和时间，不给内容。"""
    from . import configs, panorama

    out: list[Task] = []
    last = select(func.max(AgentRun.id)).where(AgentRun.project_id.in_(managed)).group_by(AgentRun.project_id)
    runs = {r.project_id: r for r in db.scalars(select(AgentRun).where(AgentRun.id.in_(last)))}   # #1115：一次取齐
    for pid in managed:
        run = runs.get(pid)
        if run is None or run.status not in panorama.WORKING_RUN:
            continue
        p = db.get(Project, pid)
        try:
            chain = configs.snapshot(db, p)["chain"]
        except Exception:      # 配置有问题时全景自会报，不在这里报
            continue
        if run.step_index >= len(chain):
            continue
        step = chain[run.step_index]
        eta, late = panorama.run_eta(db, run, step["key"])
        if not late:
            continue
        code = codes[pid]
        out.append(Task(kind="run_delay", ref_id=run.id, title=f"交付链第 {step['number']} 步 {step['name']} 延迟",
                        link=f"/kb/card/stuck?ref={run.id}&project={code}", project_code=code,   # #1234 K2 ②：卡内处理
                        impact=1.0, created_ts=_ts(run.updated_at),
                        situation="AI 处理已超过预计用时 2 倍", supplement=f"预计完成：{beijing(eta):%m-%d %H:%M}（北京时间）",
                        impact_text="下游交付件会顺延；可在卡里停止这次运行或暂停项目，重跑在项目“交付管理”页"))
    return out


def _client_requests(db: Session, managed: set[int], codes: dict[int, str]) -> list[Task]:
    """#1237 G2：未落实的客户要求 / 安全事件通知，给项目经理。安全事件和已超期的恒为今天必须。"""
    from . import client_requests as cr

    now = _utcnow()
    out: list[Task] = []
    for r in cr.open_for(db, managed):
        code, due = codes[r.project_id], aware(r.due_at)
        late, incident = due < now, r.kind in cr.HOURS_24
        out.append(Task(kind="client_request", ref_id=r.id, project_code=code, link=f"/project/{code}/exc#client-requests",
                        title=f"{cr.KINDS[r.kind]}（{r.ref}）" + ("已超期" if late else ""),
                        impact=5.0 if incident or late else 2.0, created_ts=_ts(r.created_at), urgent=incident or late,
                        late=late, due=due.astimezone(cr.BJ).date(),
                        situation=("客户误交资料已删除：24 小时内告知客户" if r.kind == "misfiled"
                                   else "安全事件：发现后 24 小时内通知客户" if incident else "客户书面要求：5 个工作日内落实"),
                        supplement=f"期限：{beijing(due):%m-%d %H:%M}（北京时间）",
                        impact_text="超期会升级给业务负责人；这是对客户的合同承诺"))
    return out


def _client_overdue(db: Session) -> list[Task]:
    from . import client_requests as cr

    out: list[Task] = []
    for r in cr.overdue(db, _utcnow()):
        p = db.get(Project, r.project_id)
        code, due = p.code if p else "", aware(r.due_at)
        out.append(Task(kind="client_overdue", ref_id=r.id, project_code=code, link=f"/project/{code}/exc#client-requests",
                        title=f"{code} {cr.KINDS[r.kind]}超期未落实", impact=5.0, created_ts=_ts(r.created_at),
                        urgent=True, late=True, situation=f"期限 {beijing(due):%m-%d %H:%M}（北京时间）已过",
                        impact_text="督促项目经理落实并向客户说明"))
    return out


NO_PROXY = {"deliverable_review", "resign", "expert_review", "deletion"}   # #1767：必须本人担责的签署 / 删除确认


def proxied(db: Session, user: User, have: set[tuple[str, int]]) -> list[Task]:
    """六期 #1767（总成 F.7）：本人正代理的人的项目卡（只限两人同在的项目；签署不可代理，签署、补签、删除确认卡不进）。"""
    from ..core import proxy

    out: list[Task] = []
    for _p, boss in proxy.covering(db, user):
        codes = set(proxy.shared(db, boss.id, user.id).values())
        for t in stored(db, boss):
            if t.domain != "project" or t.project_code not in codes or t.kind in NO_PROXY or (t.kind, t.ref_id) in have:
                continue
            t.proxy_for, t.proxy_name = boss.username, boss.display_name or boss.username
            have.add((t.kind, t.ref_id))
            out.append(t)
    return out


def summary(db: Session, user: User) -> dict:
    """排序结果按人缓存（#1998）：键 = 本人待办表各行的计算时刻 + 计算时读到的各表版本号 + 北京日期与设置指纹 + 现算来源；
    任一变了或超过 tasks_summary_cache_seconds 即重排。返回的 tasks 是新列表，卡片对象只读。"""
    st = get_settings()
    have = task_store.rows(db, user.id)
    current, stamp = task_store.versions(db), task_store.stamp()
    live = _live(db, user)
    own = (stamp, _rows_key(have), json.dumps([_dump(t) for t in live], ensure_ascii=False, sort_keys=True, default=str))
    hit = _SUMMARY.get(user.id) if st.tasks_summary_cache_seconds > 0 else None
    now = _utcnow()
    if (hit is not None and hit[0] == own and (now - hit[2]).total_seconds() < st.tasks_summary_cache_seconds
            and all(current.get(t, 0) == v for t, v in hit[1].items())):
        return {**hit[3], "tasks": list(hit[3]["tasks"])}
    with task_store.capture() as seen:
        out = _summary(db, user, have, current, stamp, live)
    if st.tasks_summary_cache_seconds > 0:
        have2 = task_store.rows(db, user.id)               # 当场补算过的来源计算时刻变了：按补算后的行记键
        own = (stamp, _rows_key(have2), own[2])
        if len(_SUMMARY) >= DECODED_MAX:
            _SUMMARY.clear()
        _SUMMARY[user.id] = (own, {t: current.get(t, 0) for t in task_store._deps(seen)}, now, out)
    return {**out, "tasks": list(out["tasks"])}


_SUMMARY: dict[int, tuple] = {}


def _rows_key(have: dict) -> tuple:
    """待办表各行的计算时刻（刚写入的带时区、从库里读回的可能不带：统一去掉时区再比）。"""
    return tuple(sorted((n, r.computed_at.replace(tzinfo=None).isoformat()) for n, r in have.items()))


def _summary(db: Session, user: User, have: dict, current: dict[str, int], stamp: str, live: list[Task]) -> dict:
    w = weights()
    st = get_settings()
    expert = KNOWLEDGE_EXPERT in roles_of(db, user.id)
    week_cap = st.tasks_expert_week_minutes if expert else None
    with shared_reads():                               # #950：取舍卡逐位专家收集，共用一次读取
        own, refreshing = _stored(db, user, have, current, stamp, live)   # 六期 A195：只查待办表；#1998 过期的排刷新、先给旧数据
        items = split_long(own + proxied(db, user, {(t.kind, t.ref_id) for t in own}))
    ranked, queued = cap_knowledge(rank(items, w), st.tasks_knowledge_cap, week_cap)
    folded = apply_quota(ranked, w.quota)
    counts = _tally(ranked)                            # #1275：一律按卡数；#1652 一遍数齐各维度
    from .panorama import auto_done

    live_m = _memberships(db, user)
    today = clock.today()                               # 与接口里卡片的 overdue 同一口径
    return {"pending": len(counts["all"]), "minutes": sum(t.minutes for t in ranked),
            "auto_done": auto_done(db, {m.project_id for m in live_m}), "quota": w.quota, "folded": folded, "weights": {"impact": w.impact, "uncertainty": w.uncertainty},
            "kinds": {k: {"name": n, "available": k not in UNAVAILABLE, "count": len(counts["kind", k])} for k, n in KINDS.items()},
            "tasks": ranked, "member_projects": member_projects(db, user), "queued": queued,
            "layers": {k: {"name": n, "count": len(counts["layer", k])} for k, n in LAYERS.items()},
            "groups": {k: {"name": n, "count": len(counts["group", k])} for k, n in GROUPS.items()},
            "domains": {d: len(counts["domain", d]) for d in ("project", "knowledge")},
            "counts": {"today": len(counts["layer", "today"]), "week": len(counts["layer", "week"]),
                       "later": len(counts["layer", "wait"]), "overdue": sum(1 for t in ranked if t.overdue_on(today)),
                       "done_this_week": done_this_week(db, user.id), "total": len(ranked)},
            "refreshing": refreshing,
            "week": None if week_cap is None else {
                "cap_minutes": week_cap, "planned_minutes": sum(t.minutes for t in ranked if t.know_type)}}


def return_task(db: Session, user: User, kind: str, ref_id: int, reason: str) -> TaskReturn:
    """退回：对象必须在本人的待办里且本人能处理（否则 404，不暴露是否存在）。"""
    if kind not in RETURNABLE:
        raise TaskError(422, f"“{KINDS.get(kind, kind)}”不能从这里退回")
    same = [*KB_REVIEW_KINDS, "kb_review"] if _norm(kind) == "kb_review" else [kind]
    if db.scalar(select(TaskReturn.id).where(TaskReturn.kind.in_(same), TaskReturn.ref_id == ref_id,
                                             TaskReturn.status.in_(PENDING_RETURN))):
        raise TaskError(409, "已退回，等 Agent 重写")
    task = next((t for t in collect_items(db, user, kinds=set(same))     # 六期 A195：只算本类
                 if _norm(t.kind) == _norm(kind) and t.ref_id == ref_id and not t.blocked), None)
    if task is None:
        raise TaskError(404, "没有这项待办")
    pid = db.scalar(select(Project.id).where(Project.code == task.project_code)) if task.project_code else None
    ret = TaskReturn(kind=kind, ref_id=ref_id, project_id=pid, user_id=user.id, reason=reason, status="queued")
    db.add(ret)
    db.flush()
    ret.job_id = jobs.enqueue(db, REWRITE_JOB, {"return_id": ret.id}, created_by=user.username,
                              project_code=task.project_code)
    db.commit()
    return ret


@jobs.handler(REWRITE_JOB, model=True)
def _rewrite(payload: dict, ctx: jobs.JobContext) -> None:
    """排队入口：Agent 重写接上前只把状态推进到 waiting_agent（不改 Agent md，不调模型）。"""
    from ..core.db import SessionLocal

    with SessionLocal() as db:
        ret = db.get(TaskReturn, int(payload.get("return_id", 0)), with_for_update=True)
        if ret is not None and ret.status == "queued":
            ret.status = "waiting_agent"
        db.commit()


def delete_for_project(db: Session, project_id: int) -> int:
    task_store.purge(db)                               # 六期 A195：待办表卡片带项目代号，整表清空后重算
    return db.execute(delete(TaskReturn).where(TaskReturn.project_id == project_id)).rowcount or 0


# ---------- 六期 A195（#1439）：待办表（app/project/task_store.py） ----------

def _src_capacity(c: Ctx) -> list[Task]:
    from . import capacity_trade                        # #791：专家工时排满 → 给负责人的取舍卡

    return capacity_trade.tasks(c.db, c.user)


CAPACITY = Source("capacity_trade", _src_capacity, {"capacity_trade"})
STORED: tuple[Source, ...] = (*(s for s in SOURCES if not s.live), CAPACITY)   # 进待办表的来源（“我的任务”口径，routed）


def _dump(t: Task) -> dict:
    d = asdict(t)
    d["due"] = t.due.isoformat() if t.due else None
    return d


def _load(d: dict) -> Task:
    """d 可能来自 _decode 的共用缓存：卡内字段、明细逐条复制，读出的 Task 随便改。"""
    d = dict(d)
    d["due"] = date.fromisoformat(d["due"]) if d.get("due") else None
    d["refs"], d["projects"] = tuple(d.get("refs") or ()), tuple(d.get("projects") or ())
    d["fields"] = [dict(x) for x in d.get("fields") or ()]
    d["items"] = [dict(x) for x in d.get("items") or ()]
    return Task(**d)


_DECODED: dict[str, list[dict]] = {}
DECODED_MAX = 512                                      # 约等于同时在线的人 × 来源数；满了整个清掉重来


def _decode(payload: str) -> list[dict]:
    """待办表 payload 按内容复用解析结果（#1652：负责人每请求要解析几百条，内容没变就不重解析）。返回值只读。"""
    got = _DECODED.get(payload)
    if got is None:
        if len(_DECODED) >= DECODED_MAX:
            _DECODED.clear()
        got = _DECODED[payload] = json.loads(payload)
    return got


DONE = "_done_week"                                    # #1998：待办表里每人一行，记本周（北京）从清单里办掉的条目（不是来源）


def _week() -> str:
    y, w, _ = beijing(_utcnow()).isocalendar()
    return f"{y}-W{w:02d}"


def _done_track(db: Session, user_id: int, have: dict, gone: set[str], back: set[str]) -> None:
    """本周已完成（#1998 取后端真数）：重算时上次在清单里、这次不在了的条目记为办掉；又回到清单的去掉。跨周清零。"""
    row = have.get(DONE)
    got = json.loads(row.payload) if row is not None else {}
    keys = set(got.get("keys") or ()) if isinstance(got, dict) and got.get("week") == _week() else set()
    new = (keys | gone) - back
    if new == keys and row is not None and got.get("week") == _week():
        return
    if row is None:
        row = have[DONE] = TaskItem(user_id=user_id, source=DONE)
        db.add(row)
    row.payload = json.dumps({"week": _week(), "keys": sorted(new)[:5000]}, ensure_ascii=False)
    row.computed_at = utcnow()


def done_this_week(db: Session, user_id: int) -> int:
    payload = db.scalar(select(TaskItem.payload).where(TaskItem.user_id == user_id, TaskItem.source == DONE))
    got = json.loads(payload) if payload else {}
    return len(got.get("keys") or ()) if isinstance(got, dict) and got.get("week") == _week() else 0


def _keys(items: list[dict]) -> set[str]:
    return {f"{d.get('kind')}:{r}" for d in items if not d.get("blocked") for r in (d.get("refs") or (d.get("ref_id"),))}


def _recompute(db: Session, user: User, names: set[str], have: dict, current: dict[str, int], st: str) -> dict[str, list[Task]]:
    """只重算 names 这几类来源并写回待办表；依赖 = 上下文（本人角色、在办项目）读到的表 + 本来源读到的表。"""
    with task_store.capture() as base:
        c = _ctx(db, user, True)
    out: dict[str, list[Task]] = {}
    gone: set[str] = set()
    back: set[str] = set()
    for s in STORED:
        if s.name not in names:
            continue
        with task_store.capture() as seen:
            got = s.fn(c) if s.guard is None or s.guard(c) else []
        out[s.name] = got
        dumped = [_dump(t) for t in got]
        if s.name in have:
            new = _keys(dumped)
            gone |= _keys(_decode(have[s.name].payload)) - new
            back |= new
        task_store.save(db, user.id, have, s.name, dumped, task_store._deps(seen | base), current, st)
    if gone or DONE in have:
        _done_track(db, user.id, have, gone, back)
    try:
        db.commit()
    except IntegrityError:                              # 同一人两个请求同时补算：以先写入的为准，本次结果照用
        db.rollback()
    return out


def _stale(have: dict, current: dict[str, int], st: str) -> set[str]:
    now = _utcnow()
    return {s.name for s in STORED if not task_store.fresh(have.get(s.name), current, st, now)}


def refresh(db: Session, user: User) -> int:
    """worker（tasks.refresh）：只重算这个人过期的来源，返回重算了几类。"""
    have = task_store.rows(db, user.id)
    current, st = task_store.versions(db), task_store.stamp()
    names = _stale(have, current, st)
    if names:
        _recompute(db, user, names, have, current, st)
    return len(names)


def stored(db: Session, user: User) -> list[Task]:
    """“我的任务”读路径（见 _stored）。"""
    return _stored(db, user)[0]


def _live(db: Session, user: User) -> list[Task]:
    """进程内状态的来源（网关排队）不进表，读时现算。"""
    lite = Ctx(db=db, user=user, routed=True, me=user.username, roles=set(roles_of(db, user.id)))
    return [t for s in SOURCES if s.live for t in (s.fn(lite) if s.guard is None or s.guard(lite) else [])]


def _stored(db: Session, user: User, have: dict | None = None, current: dict[str, int] | None = None,
            st: str | None = None, live: list[Task] | None = None) -> tuple[list[Task], bool]:
    """按来源读待办表（聚合、提醒、退回在读时做）。从没算过的来源当场只算本类再写回；
    过期的（#1998，tasks_read_stale）不当场重算：给旧数据、排一个只刷本人的 tasks.refresh，返回 refreshing=True。"""
    have = task_store.rows(db, user.id) if have is None else have
    if current is None or st is None:
        current, st = task_store.versions(db), task_store.stamp()
    for n, row in have.items():                          # 读到的各行依赖也记给外层（summary 缓存键、代理人的卡）
        task_store.note(json.loads(row.deps or "{}"))
    names = _stale(have, current, st)
    refreshing = False
    if names and get_settings().tasks_read_stale:
        old = names & have.keys()
        names -= old
        if old:
            refreshing = True
            task_store.request(db, user.id)
    by = _recompute(db, user, names, have, current, st) if names else {}
    for n, row in have.items():
        if n not in by and n != DONE:
            by[n] = [_load(d) for d in _decode(row.payload)]
    live_tasks = _live(db, user) if live is None else [replace(t) for t in live]
    by.update({s.name: [] for s in SOURCES if s.live})
    out = _group_kb(finish(db, [t for s in SOURCES for t in by.get(s.name, [])] + live_tasks))
    for t in out:
        t.fill()
    return out + by.get(CAPACITY.name, []), refreshing
