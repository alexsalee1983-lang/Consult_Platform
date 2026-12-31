"""运维命令行。在后端容器里执行，例如：

    docker compose exec backend python -m app.cli create-user --username zhangsan --display-name 张三
    docker compose exec backend python -m app.cli unlock --username zhangsan
    docker compose exec backend python -m app.cli reset-totp --username zhangsan
    docker compose exec backend python -m app.cli totp-rekey      # 轮换 TOTP_KEYS 后重新加密全部账号的 TOTP 密钥
    docker compose exec backend python -m app.cli grant-role --username zhangsan --role consultant
    docker compose exec backend python -m app.cli grant-role --username wangwu --role security_auditor
    docker compose exec backend python -m app.cli list-users
    docker compose exec backend python -m app.cli add-member --project GRID-B --username zhangsan --role manager
    docker compose exec backend python -m app.cli create-project --code BANK-D --industry 银行 --tier standard --manager zhangsan
    docker compose exec backend python -m app.cli retention-report
    docker compose exec backend python -m app.cli deletion-scan
    docker compose exec backend python -m app.cli deletion-report [--all]

项目成员日常由项目经理在网页上调整；add-member 只用于给还没有项目经理的项目指定第一位经理，或应急。
create-project 立项（一期没有网页立项）：项目代号只用客户代号（不写客户真实名称），立项时必须定档，同时指定首位项目经理；
自动建 D1～D8 交付件（未开始）。
retention-report 列出已验收项目的保留期和到期状态（只有代号和日期，不含客户内容），供负责人跟踪到期删除。
loadtest-accounts 只在开发、测试环境建压测账号（凭据写文件，见 loadtest/README.md）。
e2e-seed 只在开发、测试环境按关口造“该关口已放行”的虚拟项目，供全链 e2e 分段开跑（A256，见 app/cli/e2e_seed.py）。
deletion-scan 立即为已到期项目发起删除申请（worker 每小时自动做）；deletion-report 列出删除申请和删除记录。
删除本身只能由业务负责人在网页上确认（规则见 app/project/deletion.py），命令行不提供直接删除。
安全审计员由单独任命，只能用 grant-role / revoke-role 在服务器上授予或撤销，任何网页接口都做不到。
口令交互输入，不出现在命令行参数和 shell 历史里。TOTP 密钥只显示一次，请当面交给用户录入认证器。
所有操作写入审计日志（操作人记为 cli）。

命令实现按领域分在 accounts / ops / kb / evals 子模块（A196 拆包）；本文件只放参数解析。
"""
from __future__ import annotations

import argparse

from ..core.migrate import KbSplitPending, upgrade_to_head
from ..core.permissions import PROJECT_ROLES, ROLE_NAMES
from .accounts import (  # noqa: F401
    _ask_password,
    _show_totp,
    create_user,
    _get,
    unlock,
    reset_totp,
    totp_rekey,
    _change_role,
    _names,
    grant_role,
    revoke_role,
    add_member,
    PROJECT_CODE,
    TIERS,
    SYSTEM_ACTORS,
    create_project,
    LOADTEST_PREFIX,
    loadtest_accounts,
    list_users,
)
from .e2e_seed import STAGES as E2E_STAGES, e2e_seed
from .ops import (  # noqa: F401
    retention_report,
    deletion_scan,
    deletion_report,
    storage_provision,
    indicators_cmd,
    _head_hash,
    backup_record,
    kb_snapshot_last_ok,
    kb_snapshot_record,
    kb_sync_record,
    _git_hash,
    verify_audit,
    quality_fp_stats,
    usage_report,
    catalog_check,
    product_check,
    product_new,
    jobs_status,
    jobs_cancel,
    jobs_dedup,
    jobs_stuck,
    selfcheck,
    kb_split,
    kb_reembed,
)
from .kb import (  # noqa: F401
    kb_intake_purge,
    kb_recheck_scan,
    kb_auto_renew,
    kb_candidate_promote,
    kb_ingest_run,
    kb_batch_rollback,
    kb_ingest_exceptions,
    kb_grade_scan,
    kb_flow,
    kb_health_snapshot,
    kb_discovery_clean,
    kb_slot_check,
    kb_basis_clauses,
    kb_reconcile,
    kb_signoff_export,
    kb_control_link,
    kb_controls_import,
    kb_control_reduce,
    kb_mapping_import,
    kb_review_backfill,
    kb_ref_backfill,
    kb_sample_agent,
    kb_sample_analysis,
    kb_agent_backfill,
    kb_evidence_fill_backfill,
    kb_evidence_fill_stats,
    kb_disposition,
    kb_disposition_check,
    kb_disposition_owner,
    kb_disposition_republish,
    kb_disposition_undo,
    kb_reject_reconcile,
    kb_source_fill_stats,
    kb_fill_guard_recheck,
    kb_fill_guard_stats,
    kb_source_fill_backfill,
    kb_agent_review_rerun,
    kb_source_split,
    kb_reg_lifecycle,
    kb_basis_reconcile,
    kb_basis_check,
    kb_ref_check,
    _knowledge_user,
    kb_import,
    kb_export,
    kb_import_export,
    kb_reconfirm_scan,
    kb_source_registry,
    kb_source_seed,
    kb_retire,
    kb_source_transition,
    kb_acquire_sources,
    extraction_week,
    silent_mining,
    interview_plan,
    survey_import,
    kb_acquire_now,
    kb_acquire_dispatch,
    kb_acquire_import,
    kb_gap_manual,
    kb_watch_feed,
    kb_source_publish,
    kb_draft,
)
from .evals import (  # noqa: F401
    agent_eval_lint,
    agent_eval_majority,
    eval_gate_summary,
    eval_gate_run,
    agent_eval,
    kb_assembly_eval,
    kb_eval,
)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m app.cli", description="安全咨询 Agent 平台运维命令")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create-user", help="创建本地账号（交互输入口令，生成 TOTP 密钥）")
    c.add_argument("--username", required=True)
    c.add_argument("--display-name", default="")
    c.set_defaults(func=create_user)
    u = sub.add_parser("unlock", help="解除登录失败锁定")
    u.add_argument("--username", required=True)
    u.set_defaults(func=unlock)
    r = sub.add_parser("reset-totp", help="重置动态码密钥（用户换手机时）")
    r.add_argument("--username", required=True)
    r.set_defaults(func=reset_totp)
    role_help = "，".join(f"{k}={v}" for k, v in ROLE_NAMES.items())
    sub.add_parser("totp-rekey", help="用 TOTP_KEYS 第一把密钥重新加密全部账号的 TOTP 密钥（密钥轮换后执行）")         .set_defaults(func=totp_rekey)
    g = sub.add_parser("grant-role", help="授予系统角色（安全审计员只能用此命令授予）")
    g.add_argument("--username", required=True)
    g.add_argument("--role", required=True, choices=sorted(ROLE_NAMES), help=role_help)
    g.set_defaults(func=grant_role)
    v = sub.add_parser("revoke-role", help="撤销系统角色")
    v.add_argument("--username", required=True)
    v.add_argument("--role", required=True, choices=sorted(ROLE_NAMES), help=role_help)
    v.set_defaults(func=revoke_role)
    sub.add_parser("list-users", help="列出用户和角色").set_defaults(func=list_users)
    am = sub.add_parser("add-member", help="把用户加入项目或调整项目内身份（给没有项目经理的项目指定首位经理、应急）")
    am.add_argument("--project", required=True, help="项目代号，如 GRID-B")
    am.add_argument("--username", required=True)
    am.add_argument("--role", required=True, choices=sorted(PROJECT_ROLES), help="manager=项目经理，member=项目成员")
    am.set_defaults(func=add_member)
    cp = sub.add_parser("create-project", help="立项：建项目和 D1～D8 交付件，指定首位项目经理（一期没有网页立项）")
    cp.add_argument("--code", required=True, help="客户代号，如 BANK-D（不写客户真实名称）")
    cp.add_argument("--tier", required=True, choices=sorted(TIERS), help="standard=标准保护，strict=严格保护（立项时必须定档）")
    cp.add_argument("--manager", required=True, help="首位项目经理的用户名")
    cp.add_argument("--product", default="SOC", help="服务产品代号（products/ 下 ready 的产品，默认 SOC）")
    cp.add_argument("--module", action="append", help="勾选的模块代号，可重复；只能选产品允许的 ready 模块")
    cp.add_argument("--service", default="", help="显示名（默认用产品名称）")
    cp.add_argument("--industry", default="", help="行业，如 银行")
    cp.add_argument("--weeks", type=int, default=12, help="计划周数（默认 12）")
    cp.add_argument("--org-type", default="", help="组织类型（可空）：central_soe 央企、local_soe 地方国企、private 民营企业、foreign 外资企业、"
                    "government 政府机关、institution 事业单位、other 其他")
    cp.set_defaults(func=create_project)
    rr = sub.add_parser("retention-report", help="已验收项目的保留期与到期状态（--all 含未验收）")
    rr.add_argument("--all", action="store_true")
    rr.set_defaults(func=retention_report)
    ip = sub.add_parser("kb-intake-purge", help="一次性清理投料残留（如冒烟测试的 smoke.md）：按文件名 + 上传人撤回，记审计")
    ip.add_argument("--filename", required=True)
    ip.add_argument("--uploader", required=True)
    ip.add_argument("--dry-run", action="store_true", help="只列出将清理的份数，不删除")
    ip.set_defaults(func=kb_intake_purge)
    sub.add_parser("kb-recheck-scan", help="立即扫描交付件里的知识引用，标记使用反馈待复查（worker 每天自动执行）")         .set_defaults(func=kb_recheck_scan)
    sub.add_parser("kb-auto-renew", help="立即扫描有效期到期的知识条目：无异常自动续期，有异常转复核（worker 每天自动执行）").set_defaults(func=kb_auto_renew)
    sub.add_parser("deletion-scan", help="立即扫描到期项目并发起删除申请（worker 每小时自动执行）")         .set_defaults(func=deletion_scan)
    dr = sub.add_parser("deletion-report", help="未完成的删除申请（--all 含已删除、已撤销）")
    dr.add_argument("--all", action="store_true")
    dr.add_argument("--monthly", action="store_true", help="按申请月份汇总（只有计数，二期 C5 O6）")
    dr.set_defaults(func=deletion_report)
    a = sub.add_parser("verify-audit", help="校验审计哈希链（发现问题时退出码为 2）")
    a.add_argument("--expect-head", default=None, help="之前记下的链头哈希，校验它仍在链上")
    a.set_defaults(func=verify_audit)
    sub.add_parser("quality-fp-stats", help="各类阻断的驳回率（误报率）与自动校准状态（四期 A18②）"
                   ).set_defaults(func=quality_fp_stats)
    us = sub.add_parser("usage-report", help="大模型用量汇总")
    us.add_argument("--days", type=int, default=30)
    us.add_argument("--by", default="username,project_code,model",
                    help="汇总维度，逗号分隔：username / project_code / model")
    us.set_defaults(func=usage_report)
    sub.add_parser("jobs", help="后台任务状态").set_defaults(func=jobs_status)
    jd = sub.add_parser("jobs-dedup", help="#2110：重复排队清理，每个对象只留一条排队中的任务，其余取消并审计（只改任务状态）")
    jd.add_argument("--kind", default="kb.evidence_fill", help="任务种类")
    jd.add_argument("--key", default="version_id", help="payload 里标识对象的键")
    jd.add_argument("--dry-run", action="store_true", help="只打印计数，不改动")
    jd.set_defaults(func=jobs_dedup)
    jc = sub.add_parser("jobs-cancel", help="#2142：取消单个排队中或执行中的任务（判失败并审计，只改任务状态）")
    jc.add_argument("id", type=int, help="任务编号")
    jc.set_defaults(func=jobs_cancel)
    js = sub.add_parser("jobs-stuck", help="#2142：列出运行超过阈值的任务，有则退出码 1 供看门狗告警")
    js.add_argument("--minutes", type=int, default=60, help="阈值分钟数（长任务、限时任务按各自时限放宽）")
    js.set_defaults(func=jobs_stuck)
    sub.add_parser("catalog-check", help="校验服务产品、模块与行业包配置（products/、modules/、industries/）").set_defaults(func=catalog_check)
    pc = sub.add_parser("product-check", help="产品就绪自检：逐项列出还缺什么（不带代号查全部；必需项不过退出码 1）")
    pc.add_argument("code", nargs="?", default="")
    pc.set_defaults(func=product_check)
    pn = sub.add_parser("product-new", help="新产品脚手架：生成 draft 骨架与占位文件，并列出待补清单（不覆盖已有文件）")
    pn.add_argument("code")
    pn.add_argument("--name", required=True)
    pn.add_argument("--domain", required=True, help="知识库一级目录代号：GOV/CMP/DAT/OPS/RES/ARC")
    pn.set_defaults(func=product_new)
    sc = sub.add_parser("selfcheck", help="排一个 worker 自检任务并等待结果（成功退出码 0）")
    sc.add_argument("--wait", type=int, default=60)
    sc.set_defaults(func=selfcheck)
    sub.add_parser("kb-reembed", help="更换向量模型后，重新向量化全部已发布知识").set_defaults(func=kb_reembed)
    ki = sub.add_parser("kb-import", help="批量导入知识条目文件（只收公开资料，导入为草稿）")
    ki.add_argument("dir", help="条目文件所在目录（*.md，带元数据头）")
    ki.add_argument("--as", dest="as_user", required=True, help="以哪个知识专家或知识管理员的身份导入")
    ki.add_argument("--submit", action="store_true", help="导入后一并提交审核")
    ki.add_argument("--ai-baseline", action="store_true",
                    help="AI 基线草稿：只收专家萃取来源的虚拟样例（黄金样例、公司做法），免去标识，生产环境拒绝")
    ki.set_defaults(func=kb_import)
    ke = sub.add_parser("kb-export", help="导出已发布的公开知识及审核记录、哈希，交生产环境导入")
    ke.add_argument("out", help="导出目录（必须为空或不存在）")
    ke.add_argument("--as", dest="as_user", required=True, help="以哪个知识专家或知识管理员的身份导出")
    ke.add_argument("--include-company", action="store_true", help="另含已发布的公司做法类条目（只限测试 / 试用环境，生产拒绝）")
    ke.set_defaults(func=kb_export)
    kx = sub.add_parser("kb-import-export", help="导入 kb-export 的导出包：校验哈希、自动核验，通过的保留原审核人发布")
    kx.add_argument("dir", help="导出目录")
    kx.add_argument("--sha256", required=True, help="导出时打印的清单哈希")
    kx.add_argument("--as", dest="as_user", required=True, help="以哪个知识专家或知识管理员的身份导入")
    kx.set_defaults(func=kb_import_export)
    kd = sub.add_parser("kb-draft", help="由知识建设与萃取 Agent 从公开资料原文起草条目文件（不直接入库）")
    kd.add_argument("--source", required=True, help="公开资料文件：.docx / .pdf / .md / .txt")
    kd.add_argument("--source-detail", required=True, help="来源说明，如“中华人民共和国网络安全法（2016）全文”")
    kd.add_argument("--out", required=True, help="起草结果写到哪个目录")
    kd.add_argument("--as", dest="as_user", required=True, help="以哪个知识专家或知识管理员的身份起草")
    kd.add_argument("--product", default="", help="默认服务产品缩写，如 SOC、GEN")
    kd.add_argument("--domain", default="", help="默认一级目录缩写，如 OPS、CMP")
    kd.set_defaults(func=kb_draft)
    kss = sub.add_parser("kb-source-split", help="依据原文切条：按下载清单把法规按条、标准按条款目录切成条目文件（不入库）")
    kss.add_argument("manifest", help="下载清单 CSV（文件名、名称、文号/标准号、现行状态、切分方式……）")
    kss.add_argument("--dir", required=True, help="下载文件所在目录（清单里的文件名相对它）")
    kss.add_argument("--out", required=True, help="条目文件写到哪个目录")
    kss.set_defaults(func=kb_source_split)
    kbr = sub.add_parser("kb-basis-reconcile", help="依据变更对账（五期 B31）：季度人工清单与自动检测对账，漏项退出码 2")
    kbr.add_argument("manifest", help="最近一次季度核对清单 CSV（同 kb-basis-check）")
    kbr.add_argument("--date", help="对账日 YYYY-MM-DD，缺省今天")
    kbr.set_defaults(func=kb_basis_reconcile)
    kbc = sub.add_parser("kb-basis-check", help="依据变更登记：核对清单与库内依据比对，--apply 自动登记时效变更"
                         "（季度人工清单已停用，五期 B31；只在例外时手工用）")
    kbc.add_argument("manifest", help="核对清单 CSV（表头同下载清单：名称、文号/标准号、版本、现行状态、替代文件、施行日期）")
    kbc.add_argument("--as", dest="as_user", required=True, help="以哪个知识管理员的身份登记（只比对时知识专家也可）")
    kbc.add_argument("--apply", action="store_true", help="自动登记时效变更：建新版本、平台核对后发布")
    kbc.add_argument("--out", default="", help="把比对结果写成 JSON 文件")
    kbc.set_defaults(func=kb_basis_check)
    krl = sub.add_parser("kb-reg-lifecycle", help="法规生命周期：按施行日、废止日切换依据现行状态，处理替代关系（worker 每日自动执行）")
    krl.add_argument("--date", default="", help="按哪一天判断（YYYY-MM-DD，默认今天）")
    krl.add_argument("--dry-run", action="store_true", help="只列出到期变化和受影响清单，不登记")
    krl.add_argument("--doc", action="append", default=[], help="只处理这个条目编号（可重复，排查用）")
    krl.set_defaults(func=kb_reg_lifecycle)
    krc = sub.add_parser("kb-ref-check", help="知识引用校验基线：快照交付件、导出脚注、对话里的知识引用，--compare 退化时退出码 2")
    krc.add_argument("--snapshot", help="快照写入的文件（含项目 id，只留在本机）")
    krc.add_argument("--compare", help="与之对比的上一次快照文件")
    krc.add_argument("--signed-only", action="store_true", help="只扫已签署交付件")
    krc.set_defaults(func=kb_ref_check)
    ksp = sub.add_parser("kb-source-publish", help="依据原文自动核验发布：从原件切条、核验，通过的平台自动发布并抽检，没通过的转人工")
    ksp.add_argument("manifest", help="下载清单 CSV（要有原网址和原件 sha256 列）")
    ksp.add_argument("--dir", required=True, help="下载文件所在目录")
    ksp.add_argument("--as", dest="as_user", required=True, help="导入人（知识专家或知识管理员）")
    ksp.add_argument("--report", default="", help="核验记录写成 JSON 文件")
    ksp.add_argument("--supersede-pending", action="store_true",
                     help="先作废同一来源切条生成、在审且无人工审核记录的旧版（来源信息补全后重跑）；默认只列出不改库")
    ksp.add_argument("--yes", action="store_true", help="与 --supersede-pending 合用：真正作废并接着重跑")
    ksp.add_argument("--dry-run", action="store_true",
                     help="积压回扫（issue 1986）：只按新分流统计自动发布 / 交 Agent 补全 / 转人工（按规则）/ 退回重采的条数，不改库")
    ksp.set_defaults(func=kb_source_publish)
    kas = sub.add_parser("kb-acquire-sources", help="知识源清单：来源确认队列的缺口经网关交 kb-builder 列清单，程序核对不编造网址")
    kas.add_argument("--out", required=True, help="清单 JSON 文件")
    kas.add_argument("--as", dest="as_user", default="", help="发起人（记用量与审计）")
    kas.set_defaults(func=kb_acquire_sources)
    ew = sub.add_parser("extraction-week", help="经验萃取一轮（四期 F4③）：收信号、先查后问过滤、派题、超时收尾")
    ew.set_defaults(func=extraction_week)
    sm = sub.add_parser("silent-mining", help="工作痕迹静默萃取一轮（五期 B46，每月一次）：候选做法派给知识专家一键认可")
    sm.set_defaults(func=silent_mining)
    ivp = sub.add_parser("interview-plan", help="萃取访谈排期一轮（六期 B49，每月一次）：每产品最多 1 次，预约进“我的任务”")
    ivp.set_defaults(func=interview_plan)
    si = sub.add_parser("survey-import", help="导入调研题库文件（四期 E2①，E1 题库格式 YAML，可多个）")
    si.add_argument("files", nargs="+")
    si.set_defaults(func=survey_import)
    kan = sub.add_parser("kb-acquire-now", help="立即全量采集：新正式来源登记首采缺口，按放大的上限排一次计划（已采过的不重开）")
    kan.add_argument("--cap", type=int, default=2000, help="本次来源确认上限（默认 2000，每周例行为 20；直接采集不占）")
    kan.set_defaults(func=kb_acquire_now)
    kad = sub.add_parser("kb-acquire-dispatch", help="导出采集下发包：本周直接采集的缺口网址与规则（白名单外拒绝）")
    kad.add_argument("--out", required=True, help="下发包 JSON 文件")
    kad.add_argument("--max", type=int, default=None, help="每包在途网址上限（默认按近 24 小时初审流出，夹在 50～500，按分数取前 N）")
    kad.set_defaults(func=kb_acquire_dispatch)
    kai = sub.add_parser("kb-acquire-import", help="导入采集回传批次：核对清单、哈希、白名单，通过才关缺口并可接着自动核验发布")
    kai.add_argument("batch", help="回传批次目录（含 manifest.json）")
    kai.add_argument("--manifest", default="", help="下载清单；给了就接着走 kb-source-publish")
    kai.add_argument("--auto-manifest", action="store_true",
                     help="按来源登记表自动生成下载清单（名称、发布机关取正式来源）再走 kb-source-publish；须带 --as")
    kai.add_argument("--as", dest="as_user", default="", help="导入人（知识专家或知识管理员）")
    kai.add_argument("--report", default="", help="核验记录写成 JSON 文件")
    kai.set_defaults(func=kb_acquire_import)
    kgm = sub.add_parser("kb-gap-manual", help="登记需人工下载的缺口（网址或编号），进知识审批页“需人工下载”清单")
    kgm.add_argument("key", help="官方网址，或没有网址时用“国家 法规名称”")
    kgm.add_argument("--reason", required=True, choices=("blocked", "dns", "timeout", "no_file", "not_found", "other"),
                     help="原因类别")
    kgm.add_argument("--ref", default="", help="事件编号（如 BACKLOG-12），只许编号字符")
    kgm.set_defaults(func=kb_gap_manual)
    kwf = sub.add_parser("kb-watch-feed", help="变化监测记录（资料仓 sources/变化监测记录.csv）的有变化、取不到进缺口池")
    kwf.add_argument("csv", help="变化监测记录.csv 路径")
    kwf.add_argument("--days", type=int, default=7, help="只看近几天的记录（默认 7）")
    kwf.add_argument("--today", default="", help="基准日期 YYYY-MM-DD（默认今天）")
    kwf.set_defaults(func=kb_watch_feed)
    ksr = sub.add_parser("kb-source-registry", help="导出来源登记表里试用、正式的来源（CSV，供采集机按表抓取）")
    ksr.add_argument("--json", action="store_true", help="输出 JSON")
    ksr.set_defaults(func=kb_source_registry)
    kss = sub.add_parser("kb-source-seed", help="按资料仓已批准来源清单（CSV）批量登记为候选或试用；转正式仍须知识管理员在页面批准")
    kss.add_argument("csv", help="来源清单 CSV（列：name,url,publisher,license,authority_kind,note）")
    kss.add_argument("--as", dest="as_user", required=True, help="登记人（知识专家或知识管理员）")
    kss.add_argument("--to", choices=("candidate", "trial"), default="candidate", help="登记后的状态，默认候选")
    kss.set_defaults(func=kb_source_seed)
    kst = sub.add_parser("kb-source-transition", help="以指定知识管理员账号流转来源状态（含批准试用转正式）；规则与审计同页面")
    kst_src = kst.add_mutually_exclusive_group(required=True)
    kst_src.add_argument("--code", default="", help="来源码")
    kst_src.add_argument("--codes-file", default="", help="批量：每行一个来源码")
    kst.add_argument("--to", required=True, choices=("candidate", "trial", "active", "demoted", "retired"),
                     help="目标状态")
    kst.add_argument("--by", required=True, help="操作人：已启用的知识管理员个人账号（不能是登记人本人）")
    kst.add_argument("--reason", default="", help="理由（降级、停用必填）")
    kst.add_argument("--dry-run", action="store_true", help="只校验不写库")
    kst.set_defaults(func=kb_source_transition)
    krt = sub.add_parser("kb-retire", help="以知识管理员账号下线知识条目（按条目号或 import_key 前缀），审计写主库；"
                                           "--audit-only 给已下线但缺审计的条目补记（#2532）")
    krt_sel = krt.add_mutually_exclusive_group(required=True)
    krt_sel.add_argument("--doc-id", action="append", default=[], help="条目号，可重复")
    krt_sel.add_argument("--import-key-prefix", default="", help="import_key 前缀，如 src-d2865553（匹配“前缀-”开头）")
    krt.add_argument("--by", required=True, help="操作人：已启用的知识管理员个人账号")
    krt.add_argument("--reason", required=True, help="下线原因（审计只记前 200 字）")
    krt.add_argument("--audit-only", action="store_true", help="不改条目，只给已下线、缺 kb.retire 审计的条目补记")
    krt.add_argument("--dry-run", action="store_true", help="只列出将处理的条数，不写库")
    krt.set_defaults(func=kb_retire)
    sub.add_parser("kb-reconfirm-scan", help="立即扫描复审到期的公开知识条目，排知识审核 Agent 复查（worker 每小时自动执行）")         .set_defaults(func=kb_reconfirm_scan)
    ke = sub.add_parser("kb-eval", help="依据查询评测：准确率、命中率、相似度分布（准确率 ≥ 90%% 时退出码 0）")
    ke.add_argument("questions", help="评测题目文件（YAML）")
    ke.add_argument("--as", dest="as_user", required=True, help="以哪个用户的身份检索（可见范围按该用户）")
    ke.add_argument("--out", default="", help="把明细写成 JSON 文件")
    ke.add_argument("--compare", action="store_true",
                    help="有无知识库对比评测（二期 B1 补充）：同一批题分别不用、用知识库让模型作答，核对文件名和条款号，达标时退出码 0")
    ke.add_argument("--sweep", action="store_true",
                    help="门槛校准：按题目算依据查询、知识检索各个重排门槛下的准确率，给出推荐值（只出报告，不改配置）")
    ke.add_argument("--embed-compare", action="store_true",
                    help="向量模型对比（只在开发、测试环境）：现用 EMBED_MODEL 与候选模型各自向量化已发布切片，比向量召回命中率和 MRR")
    ke.add_argument("--b-url", default="", help="候选向量服务地址（OpenAI 兼容，如 http://embed-m3:8000/v1）；密钥放环境变量 EMBED_B_API_KEY")
    ke.add_argument("--b-model", default="", help="候选模型名，如 BAAI/bge-m3")
    ke.add_argument("--b-dim", type=int, default=0, help="候选模型向量维度，如 1024")
    ke.add_argument("--with-candidates", action="store_true",
                    help="影子评测（三期 B24①）：检索带上候选影子期的候选版本（同一条目用候选替换旧现行版本）；只对普通评测生效")
    ke.set_defaults(func=kb_eval)
    kae = sub.add_parser("kb-assembly-eval", help="章节级装配评测（三期 A24）：每章应命中知识的库内覆盖率、命中率、缺槽；"
                         "给 --baseline 时命中率不低于基线 + --min-gain 退出码 0，否则 3")
    kae.add_argument("evalset", help="评测集文件（YAML，每章 3～5 条应命中知识）")
    kae.add_argument("--as", dest="as_user", required=True, help="以哪个用户的身份检索（可见范围按该用户）")
    kae.add_argument("--strategy", default="baseline", choices=["baseline", "chapter", "slots"],
                     help="baseline 交付链步骤固定查询（现行做法）；chapter 章节查询；slots A12 按知识槽位装配")
    kae.add_argument("--out", default="", help="把明细写成 JSON 文件（可作下次的 --baseline）")
    kae.add_argument("--baseline", default="", help="基线报告 JSON（--out 写出的）")
    kae.add_argument("--min-gain", type=float, default=0.0, help="要求比基线高出多少（如 0.01 = 1 个百分点）")
    kae.add_argument("--gate", action="store_true",
                     help="A12 程序门：同时跑 baseline 和 slots，按槽位装配命中率高于基线才返回 0（否则 3）")
    kae.set_defaults(func=kb_assembly_eval)
    kar = sub.add_parser("kb-agent-review-rerun",
                         help="积压重跑：规则预判上线前知识审核 Agent 判“不重复、不冲突”没过的待审版本各重跑一次")
    kar.add_argument("--limit", type=int, default=None, help="最多排几条")
    kar.add_argument("--dry-run", action="store_true", help="只按规则预判类别打印计数，不排队")
    kar.set_defaults(func=kb_agent_review_rerun)
    kab = sub.add_parser("kb-agent-backfill",
                         help="积压回扫（issue 1986）：在审、适用知识审核 Agent 却没有 Agent 审核记录的版本补排 kb.agent_review")
    kab.add_argument("--dry-run", action="store_true", help="只按类型打印计数，不排队")
    kab.set_defaults(func=kb_agent_backfill)
    ksf = sub.add_parser("kb-source-fill-backfill",
                         help="SRC 积压回扫（issue 2027）：按清单找在审、没有补全记录的依据原文，每份排 kb.source_fill，不重新入库")
    ksf.add_argument("manifest", nargs="?", default="",
                     help="下载清单；不给（也不用 --ingest）时按库内在审 SRC 回扫（#2059），到 --dir 下所有清单里按名称、原网址找原件")
    ksf.add_argument("--dir", default="", help="原件目录；不给清单时是下载目录根（如 /srv/knowledge/downloads）")
    ksf.add_argument("--ingest", nargs="?", const="", default=None,
                     help="#2065：回扫入库流水线批次，按回传批次目录重建清单；不给目录用 KB_INGEST_DIR")
    ksf.add_argument("--retry-code", action="store_true",
                     help="#2065：只有旧文号卡点记录（没细分原因）的在审版本再排一次补全")
    ksf.add_argument("--limit", type=int, default=None, help="每个回扫任务最多排几份（--dry-run 时按总数）")
    ksf.add_argument("--dry-run", action="store_true",
                     help="本进程核、逐批打印进度，只按原因打印计数，不排队；有原件出错时退出码 1")
    ksf.set_defaults(func=kb_source_fill_backfill)
    kef = sub.add_parser("kb-evidence-fill-backfill",
                         help="非 SRC 在审依据补全回扫（issue 2055）：依据为空、用途 / 输入 / 步骤没答的在审条目各排 kb.evidence_fill"
                              "（不含 GLD / TPL / POL）")
    kef.add_argument("--limit", type=int, default=None, help="最多排几条")
    kef.add_argument("--dry-run", action="store_true", help="只按原因打印计数，不排队")
    kef.set_defaults(func=kb_evidence_fill_backfill)
    kes = sub.add_parser("kb-evidence-fill-stats", help="#2110：近 N 小时补依据做完的去向计数（发布、抽检、暂停、转人工、空跑）；"
                         "做完却一条没发布判空转，返回 1")
    kes.add_argument("--hours", type=int, default=24, help="统计近几小时，默认 24")
    kes.set_defaults(func=kb_evidence_fill_stats)
    ksf = sub.add_parser("kb-source-fill-stats", help="#2115：补全连续空转或回扫解析出错告警，有告警返回 1")
    ksf.add_argument("--batches", type=int, default=20, help="连续几次空转算告警，默认 20")
    ksf.add_argument("--hours", type=int, default=24, help="解析出错统计近几小时，默认 24")
    ksf.set_defaults(func=kb_source_fill_stats)
    kdp = sub.add_parser("kb-disposition", help="#2186：全部在审版本逐条定去向（自动发布、Agent 补全、重采、驳回、人工卡）"
                         "按去向报条数；有“无去向”返回 1（不带 --apply 只读）")
    kdp.add_argument("--json", action="store_true", help="输出 JSON（看门狗用）")
    kdp.add_argument("--apply", action="store_true", help="立即按去向执行一轮（worker 每小时自动做）")
    kdp.set_defaults(func=kb_disposition)
    kfl = sub.add_parser("kb-flow", help="#2272 N5：知识流水线五环节（采集、入库、初审、抽检、发布）流入流出与存量、"
                         "近 6 小时零流出环节（只读现算；worker 每小时告警、北京时间 09:00 记日报）；有停滞返回 1")
    kfl.add_argument("--hours", type=int, default=24, help="统计窗口小时数，默认 24")
    kfl.add_argument("--json", action="store_true", help="输出 JSON（看门狗、日报转发用）")
    kfl.add_argument("--daily", type=int, metavar="N", help="#2350：改为输出最近 N 份日报（kb.flow_daily），没有日报返回 1")
    kfl.set_defaults(func=kb_flow)

    kdc = sub.add_parser("kb-disposition-check", help="#2269：在审去向停滞、人工卡超时须人或几小时没跑一轮的告警，"
                         "有告警逐行打印并返回 1（kb_disposition_check.sh 发群用）")
    kdc.add_argument("--hours", type=float, default=3, help="超过几小时没跑一轮算告警，默认 3")
    kdc.set_defaults(func=kb_disposition_check)
    kdu = sub.add_parser("kb-disposition-undo", help="#2504：按批次撤回程序退回（Agent 已审存疑退回起草端），撤回的留人工；"
                         "默认只计数，--apply 才写")
    kdu.add_argument("--batch", required=True, help="批次号（kb-disposition / 审计 kb.disposition 的 return_batch）")
    kdu.add_argument("--apply", action="store_true", help="写入：改回在审并记审计")
    kdu.set_defaults(func=kb_disposition_undo)
    kdr = sub.add_parser("kb-disposition-republish", help="#2511：整批撤回（rolled_back）且依据原文补全已通过的在审版本逐条回发布"
                         "（未抽检的 100%% 重抽检后回候选；抽检不通过的驳回回流）；默认只计数，--apply 才跑一轮")
    kdr.add_argument("--apply", action="store_true", help="写入：跑一轮在审去向执行，打印回发布批次号（可用 kb-disposition-undo 撤回）")
    kdr.set_defaults(func=kb_disposition_republish)
    kdo = sub.add_parser("kb-disposition-owner", help="#2300：须人担责的人工卡挑最老的几条（默认 10）打印成一段推负责人，"
                         "有条目返回 1（kb_disposition_check.sh 每天调一次）")
    kdo.add_argument("--n", type=int, default=10, help="推几条，默认 10")
    kdo.add_argument("--json", action="store_true", help="输出 JSON")
    kdo.set_defaults(func=kb_disposition_owner)

    krr = sub.add_parser("kb-reject-reconcile", help="#2243：已有驳回记录、状态却仍在审的版本改为已驳回；默认只列出，--apply 才写"
                         "（worker 每小时去向执行前也会自动做）")
    krr.add_argument("--apply", action="store_true", help="写入：改为已驳回并记审计")
    krr.set_defaults(func=kb_reject_reconcile)
    kfg = sub.add_parser("kb-fill-guard-stats", help="#2143：在审 SRC 补全卡在机密级的按命中类别统计（只读，只出类别与次数）")
    kfg.set_defaults(func=kb_fill_guard_stats)
    kfr = sub.add_parser("kb-fill-guard-recheck", help="#2152：卡在机密级的在审 SRC 按现行机密级检测重检，未命中放回补全；"
                         "默认 dry-run，--apply 才写")
    kfr.add_argument("--apply", action="store_true", help="写入：未命中的放回补全队列，命中的补记类别")
    kfr.add_argument("--operator", default="cli", help="审计记的操作人，默认 cli")
    kfr.set_defaults(func=kb_fill_guard_recheck)
    krb = sub.add_parser("kb-ref-backfill", help="缺文号依据原文批量处理（#1295）：按 #1288 清单补文号、更正依据文件名、"
                         "重跑初审自动发布、下线；先 --dry-run 出计数")
    krb.add_argument("plan", help="资料仓 exports/1288_条目处理清单.csv")
    krb.add_argument("--as", dest="as_user", required=True, help="执行人（知识管理员；下线须知识管理员）")
    krb.add_argument("--dry-run", action="store_true", help="只统计，不写库")
    krb.set_defaults(func=kb_ref_backfill)
    ksa = sub.add_parser("kb-sample-agent",
                         help="依据原文 Agent 抽检（六期 #1173）：待抽检的平台核验版本排一次批量任务（KB_SAMPLE_AGENT_SRC 开启时）")
    ksa.add_argument("--dry-run", action="store_true", help="只打印待抽检条数和校准一致率，不排队")
    ksa.add_argument("--retry-temp", action="store_true", help="#2319：模型不可用类没下结论（如 mock 期返回格式无法解析）"
                     "的记录重判次数归零后照常排队；已下结论和校准记录不动")
    ksa.add_argument("--drop", type=int, action="append", default=[], metavar="VERSION_ID",
                     help="#2320：删掉该版本上误落的 Agent 抽检临时记录（只删没下结论的，可多次）")
    ksa.add_argument("--why", action="store_true",
                     help="#2468：只读，全部待抽检（sample_state=pending）按去向计数（Agent 可跑、已排队、人工规则、不在队列等）")
    ksa.add_argument("--calib-stats", action="store_true",
                     help="#2331：只读统计校准比例（全量与待抽检两种口径）和等知识专家复核的条数，不写库")
    ksa.add_argument("--calib-release", action="store_true",
                     help="#2332 方案 B：旧口径“暂不生效”挂起的校准记录（只放 Agent 判通过的）按结论一次性生效，"
                     "仍留知识专家事后复核；配 --dry-run 只统计")
    ksa.set_defaults(func=kb_sample_agent)
    ksn = sub.add_parser("kb-sample-analysis",
                         help="#2347：抽检不通过按 原因×来源×类型×批次 计数（默认，只读）；--estimate 随机抽已发布依据层估缺陷率")
    ksn.add_argument("--estimate", type=int, nargs="?", const=300, default=None, metavar="N",
                     help="随机抽 N 条（默认 300）已发布依据层版本交知识审核 Agent 判，只估不生效、不进暂停窗口")
    ksn.add_argument("--seed", type=int, default=None, help="随机种子（复现抽样）")
    ksn.add_argument("--report", default="", metavar="RUN", help="按轮次号汇总缺陷率与 95%% 区间")
    ksn.add_argument("--dry-run", action="store_true", help="配 --estimate 只报总体条数，不排队")
    ksn.set_defaults(func=kb_sample_analysis)
    kbf = sub.add_parser("kb-review-backfill",
                         help="积压补跑自动审核：在审的公开资料补排知识审核 Agent（含 A94 初审）、合规自动关、依据原文规则初审（幂等）")
    kbf.add_argument("--limit", type=int, default=None, help="最多处理几条")
    kbf.add_argument("--dry-run", action="store_true", help="只打印分类计数，不写库")
    kbf.add_argument("--retry-temp", action="store_true", help="#2319：知识审核 Agent 上次只因模型不可用类没判成"
                     "（如 mock 期返回格式无法解析）的在审版本重排审核（幂等，已在队列的不重复排）")
    kbf.set_defaults(func=kb_review_backfill)
    kcp = sub.add_parser("kb-candidate-promote",
                         help="候选影子期晋级：满 KB_CANDIDATE_DAYS 天且抽检没判不通过的候选转为已发布，抽检不通过的退回人工（worker 每天自动执行）")
    kcp.add_argument("--dry-run", action="store_true", help="只列出会晋级、退回的候选，不改动")
    kcp.set_defaults(func=kb_candidate_promote)
    kir = sub.add_parser("kb-ingest-run",
                         help="知识入库流水线（#1222）：核对回传批次→切条核验直接发布→回归评测（退化整批撤回）→排 Agent 抽检")
    kir.add_argument("batch", nargs="?", default="", help="回传批次目录（manifest.json + 文件）")
    kir.add_argument("--all", action="store_true", help="处理 KB_INGEST_DIR 下所有没处理过的批次（worker 每日同口径）")
    kir.add_argument("--as", dest="as_user", required=True, help="执行人（知识专家或知识管理员）")
    kir.add_argument("--questions", default="", help="回归题集（默认 KB_INGEST_EVAL_QUESTIONS，其次回归评测门题集）")
    kir.add_argument("--no-eval", action="store_true", help="不跑回归评测（只用于迁移、排障）")
    kir.set_defaults(func=kb_ingest_run)
    kbr = sub.add_parser("kb-batch-rollback", help="整批撤回一个入库批次（#1222），限知识管理员")
    kbr.add_argument("batch", help="批次号（G- 开头，或清单哈希前缀）")
    kbr.add_argument("--as", dest="as_user", required=True, help="知识管理员")
    kbr.set_defaults(func=kb_batch_rollback)
    kex = sub.add_parser("kb-ingest-exceptions", help="例外清单（#1222）：核验失败、Agent 拿不准、整批 / 单条撤回、整批拒收")
    kex.set_defaults(func=kb_ingest_exceptions)
    kgs = sub.add_parser("kb-grade-scan", help="条目分级（四期 B43）：按引用、采纳率和三键反馈在候选、可用、推荐之间升降（worker 每天自动执行）")
    kgs.add_argument("--dry-run", action="store_true", help="只列出会升降的条目，不改动")
    kgs.set_defaults(func=kb_grade_scan)
    khs = sub.add_parser("kb-health-snapshot", help="知识健康每日快照（六期 B56）：存当天一份，已有不重复存（worker 每天自动执行）")
    khs.set_defaults(func=kb_health_snapshot)
    sub.add_parser("kb-discovery-clean", help="新增槽位提议（#905）：旧口径提议一次性标“系统噪声已清理”（记审计，不删原记录）")        .set_defaults(func=kb_discovery_clean)
    ksc = sub.add_parser("kb-slot-check", help="槽位新格式校验（六期 C10/B65）：检查点 × 层 × 适用范围对照控制项清单")
    ksc.add_argument("--strict", action="append", metavar="PRODUCT", help="该产品还有旧格式槽位也算不通过（可多次，例 SOC）")
    ksc.set_defaults(func=kb_slot_check)
    kbc = sub.add_parser("kb-basis-clauses", help="依据条款清单（六期 B71）：产品 × 行业 × 地域到检查点，缺映射单列")
    kbc.add_argument("--product", required=True, help="产品代号，例 SOC")
    kbc.add_argument("--industry", required=True, help="行业，例 银行、电力")
    kbc.add_argument("--jurisdiction", default="CN", help="辖区代码，默认 CN（中国大陆）")
    kbc.add_argument("--deployment", default="", help="部署形态，例 云（云计算扩展要求只在写了时进清单）")
    kbc.add_argument("--out", default="", help="把明细写成 JSON 文件")
    kbc.set_defaults(func=kb_basis_clauses)
    krc = sub.add_parser("kb-reconcile", help="知识健康对账试算（六期 B70）：章节可写 / 勉强 / 不能写 / 需求未定义与可写率")
    krc.add_argument("--product", required=True, help="产品代号，例 SOC")
    krc.add_argument("--industry", required=True, help="行业，例 银行、电力")
    krc.add_argument("--jurisdiction", default="CN", help="辖区代码，默认 CN（中国大陆）")
    krc.add_argument("--out", default="", help="把明细写成 JSON 文件")
    krc.set_defaults(func=kb_reconcile)
    kso = sub.add_parser("kb-signoff-export", help="导出专家槽位认可与统一域复核结论（#857），交开发线 2 改配置升版本")
    kso.add_argument("--out", default="", help="写成 JSON 文件；不给则打印")
    kso.set_defaults(func=kb_signoff_export)
    kcl = sub.add_parser("kb-control-link", help="条目按引到的条款补挂控制项（#744）：只补空的、幂等（worker 每天自动执行）")
    kcl.add_argument("--agent", action="store_true", help="再排 Agent 按清单判断挂接的分批任务（调模型；试用机先告知负责人）")
    kcl.add_argument("--exceptions", action="store_true", help="列出低置信例外（条目编号与候选控制项）")
    kcl.set_defaults(func=kb_control_link)
    kci = sub.add_parser("kb-controls-import", help="导入控制项目录与映射（#744）：幂等（worker 每天自动执行）")
    kci.set_defaults(func=kb_controls_import)
    kcr = sub.add_parser("kb-control-reduce", help="删减或降级控制项 / 检查点（#2390）：须产品专家认可，进审计")
    kcr.add_argument("code")
    kcr.add_argument("--version", required=True, help="目录版本")
    kcr.add_argument("--checkpoint", default="", help="检查点后缀（如 a）；不给则作用于控制项")
    kcr.add_argument("--action", required=True, choices=["删减", "降级"])
    kcr.add_argument("--actor", required=True, help="提议人用户名")
    kcr.add_argument("--approver", required=True, help="认可的产品专家用户名")
    kcr.add_argument("--reason", required=True)
    kcr.set_defaults(func=kb_control_reduce)
    kmi = sub.add_parser("kb-mapping-import", help="导入扩展映射批次（#2390）：作者不能自审，新视角须业务负责人批")
    kmi.add_argument("catalog", help="控制项清单 YAML")
    kmi.add_argument("mappings", help="映射批次 YAML（batch.reviewer、新视角另写 batch.view_approver）")
    kmi.add_argument("--actor", required=True, help="提交人（作者）用户名")
    kmi.set_defaults(func=kb_mapping_import)
    ae = sub.add_parser("agent-eval", help="Agent 评测（二期 C4）：红线用例、黄金样例要点、埋雷，全部通过时退出码 0")
    ae.add_argument("path", help="评测集 YAML 文件或目录（knowledge/eval/agents）")
    ae.add_argument("--as", dest="as_user", required=True, help="以哪个用户的身份调用（记用量）")
    ae.add_argument("--product", default="", help="只跑某个产品的题")
    ae.add_argument("--agent", default="", help="只跑某个 Agent 的题")
    ae.add_argument("--out", default="", help="把明细写成 JSON 文件")
    ae.add_argument("--case-timeout", type=float, default=300, help="单题总耗时上限（秒，默认 300，0 不限）；超时记出错、继续下一题")
    ae.add_argument("--answers", default="", help="把每题答案原文写到目录（<题号>.md，只限开发、测试环境，回放核对用）")
    ae.set_defaults(func=agent_eval)
    al = sub.add_parser("agent-eval-lint", help="评测门（三期 C8，CI 跑，不连模型）：评测集格式、红线、资质用语，全部通过时退出码 0")
    al.add_argument("path", help="评测集 YAML 文件或目录（knowledge/eval/agents）；装配评测集（有 chapters）也可")
    al.add_argument("--entries", action="append", help="条目目录（可多次）：核对装配评测集 expect 的 key 都存在（四期 F6）")
    al.set_defaults(func=agent_eval_lint)
    am3 = sub.add_parser("agent-eval-majority", help="真模型多轮判定（三期 C8，测试机用）：多份 agent-eval --out 结果按每题多数判定，红线题一轮失败即不通过")
    am3.add_argument("reports", nargs="+", help="各轮 agent-eval --out 写出的 JSON")
    am3.set_defaults(func=agent_eval_majority)
    eg = sub.add_parser("eval-gate-summary", help="回归评测门（五期 F7）最近一次结论：三个指标 + 未通过题逐题命中类别（只有题号与类别，#1213）")
    eg.add_argument("--file", default="", help="摘要文件路径；默认 REGRESSION_GATE_SUMMARY（留空为系统临时目录 eval_gate_summary.json）")
    eg.set_defaults(func=eval_gate_summary)
    egr = sub.add_parser("eval-gate-run", help="回归评测门手动重跑（#2141）：按当前指纹排一次（判分代码改了指纹不变时用），已有没做完的不重复排；跑完看 eval-gate-summary")
    egr.set_defaults(func=eval_gate_run)
    lt = sub.add_parser("loadtest-accounts", help="压测账号（只在开发、测试环境）：建或重置 lt-xx 并加入压测项目；--disable 停用")
    lt.add_argument("--count", type=int, default=20)
    lt.add_argument("--project", default="LOAD-A")
    lt.add_argument("--out", default="", help="凭据文件（JSON，权限 600）；不打印到终端")
    lt.add_argument("--disable", action="store_true", help="停用全部压测账号并注销其会话")
    lt.set_defaults(func=loadtest_accounts)
    es = sub.add_parser("e2e-seed", help="e2e 分段造数（只在开发、测试环境）：造出该关口已放行的虚拟项目，输出项目代号 JSON 一行")
    es.add_argument("--product", default="SOC")
    es.add_argument("--stage", choices=E2E_STAGES, required=True)
    es.add_argument("--manager", default="", help="项目经理账号（默认 TEST_ACCOUNT_USERNAME，e2e 登录用的账号）")
    es.add_argument("--lead", default=None, help="知识取舍拍板的业务负责人账号（默认 TEST_LEAD_USERNAME）")
    es.add_argument("--writer", default="", help="d4 段 D3 / D4 起草人（项目经理以外的账号，写签分离）")
    es.set_defaults(func=e2e_seed)
    ks = sub.add_parser("kb-split", help="分库：把知识区数据从主库搬到知识区数据库并核对行数")
    ks.add_argument("--drop-source", action="store_true", help="核对一致后删掉主库里的知识区表（删数据，先经负责人同意）")
    ks.set_defaults(func=kb_split)
    sub.add_parser("storage-provision", help="对象存储最小权限：用根账号建桶、建应用账号、挂只限两个桶的策略（可重复执行）")         .set_defaults(func=storage_provision)
    ind = sub.add_parser("indicators", help="指标看板（只有数字）；--v4 出 v4.0 验收口径汇总（萃取跳过率、四格分列、四格可写率）")
    ind.add_argument("--days", type=int, default=30)
    ind.add_argument("--v4", action="store_true")
    ind.set_defaults(func=indicators_cmd)
    br = sub.add_parser("backup-record", help="备份 / 恢复脚本完成后记审计（由 scripts/backup.sh、restore.sh 调用）")
    br.add_argument("--op", choices=["create", "restore"], required=True)
    br.add_argument("--stamp", required=True)
    br.add_argument("--head-id", type=int, default=0)
    br.add_argument("--bytes", type=int, default=0)
    br.add_argument("--head-hash", default="", type=_head_hash)
    br.set_defaults(func=backup_record)
    ksr = sub.add_parser("kb-sync-record", help="资料仓同步失败 / 分叉自动对齐 / 恢复时记审计（由 scripts/kb_acquire_sync.sh 调用，#1856）")
    ksr.add_argument("--state", choices=["ok", "realign", "fail"], required=True)
    ksr.add_argument("--stage", choices=["", "fetch", "merge", "save", "reset", "push", "import"], default="")
    ksr.add_argument("--ahead", type=int, default=0)
    ksr.add_argument("--behind", type=int, default=0)
    ksr.add_argument("--dirty", type=int, default=0)
    ksr.add_argument("--head", default="", type=_git_hash)
    ksr.add_argument("--upstream", default="", type=_git_hash)
    ksr.add_argument("--saved", default="", help="另存目录名（时间-哈希前缀）")
    ksr.add_argument("--batch", default="", help="回传批次号（阶段 import，#2100）")
    ksr.set_defaults(func=kb_sync_record)
    ksn = sub.add_parser("kb-snapshot-record", help="知识快照成功 / 失败时记审计（由 scripts/kb_snapshot.sh 调用，#2095）")
    ksn.add_argument("--state", choices=["ok", "fail"], required=True)
    ksn.add_argument("--stage", choices=["", "export", "copy", "push"], default="")
    ksn.add_argument("--count", type=int, default=0)
    ksn.set_defaults(func=kb_snapshot_record)
    sub.add_parser("kb-snapshot-last-ok", help="打印最近一次成功知识快照的 Unix 秒数，没有为 0（kb_snapshot.sh --check 用，#2181）"
                   ).set_defaults(func=kb_snapshot_last_ok)
    args = p.parse_args(argv)
    if args.func in (catalog_check, product_check, product_new, kb_source_split, agent_eval_lint, agent_eval_majority):      # 只读配置文件，不连数据库（开发线 2 本地校验用）
        return args.func(args)
    try:
        upgrade_to_head()
    except KbSplitPending:
        if args.func is not kb_split:
            raise
    return args.func(args)

