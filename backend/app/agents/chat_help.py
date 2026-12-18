"""顾问对话“为什么被拦”“我的待办”两个只读工具（六期 A85，负责人 2026-12-04“ok”）。

- 为什么被拦（help.why_blocked）：不另写规则，直接调用平台同一套判断——签署能否进行用 quality.sign_checks
  （写签分离、先行启动合同、关口 1 进入条件、核对与签署合并、未提交 / 提交后改过、质量门禁，与 sign() 同口径），
  签署权限用 quality._is_manager，资料导入用 intake.data_refusal，关口 1 用 intake.gate1_missing，
  删除用 deletion.open_request。每条原因附解法（去哪个页面做什么），只给跳转入口，写入类仍不进对话（P-02）。
- 我的待办（help.my_tasks）：复用 A84 我的任务 my_tasks.summary 同一查询，只取前若干条的标题、类别、急缓、截止和入口。
- 都经 tools.invoke：授权、硬规则、非成员 404、审计（只记长度）照旧；结果过机密级检测与假名化在网关里做。
"""
from __future__ import annotations

from typing import Any
from urllib.parse import quote

from sqlalchemy.orm import Session

from ..models import Project, User
from ..core.permissions import is_manager

# 原因代号 → 解法（原因本身由平台规则给出，这里只说去哪里处理）
FIX = {
    "not_manager": "签署只能由本项目项目经理完成；请联系项目经理，或在“我的任务”里看是否有你能先做的事",
    "signed": "已签署，无需再签；要改动请在交付件页生成更正版 / 增量版",
    "write_sign_separation": "在交付件审阅页请原因里列出的另一位项目经理复核这些章的当前版本，或由那位项目经理签署",
    "contract_missing": "在立项页上传正式合同并核对要点卡，合同签署后再签 D8",
    "gate1_missing": "在立项页补齐原因里列出的关口 1 进入条件（核对要点卡、先行启动确认；授权书签回不卡开工）",
    "merged": "在交付件页先发起质量评审并处理评审问题，评审 0 问题后再核对与签署",
    "not_submitted": "顾问审核完成后在交付件页“提交签署”（提交前门禁要通过）",
    "stale": "提交后有修改：在交付件页重新发起质量评审，通过后重新提交签署",
    "gate": "在交付件页处理评审阻断项（可用一键修订），或由项目经理写理由驳回评审提出的阻断",
    "data_refusal": "在立项页上传授权书签字页由 Agent 核验（或手工登记授权台账、处理档位确认卡），之后才能导入客户资料",
    "expert_pending": "深度交付的交付件须由本项目的知识专家（非起草人）在交付件页审阅通过，之后项目经理才能签署",
    "deletion_open": "删除申请由业务负责人在“删除确认”页确认或撤销；未结束前不能再发起新的删除申请",
}
NOTE = "只读查询：解法里的操作请到对应页面完成，对话里不执行写入。"


def _item(what: str, link: str, checks: list[tuple[str, str]]) -> dict[str, Any]:
    return {"what": what, "blocked": bool(checks), "link": link,
            "reasons": [{"kind": k, "reason": r, "fix": FIX.get(k, "")} for k, r in checks]}


def why_blocked(db: Session, user: User, project: Project, dcode: str = "") -> dict[str, Any]:
    """本人在本项目里被拦的事与解法。dcode 给了只看那一份交付件（不存在返回空列表），没给看全部未签交付件。"""
    from ..project import deletion, intake, quality

    base = f"/project/{project.code}"
    manager = is_manager(db, project, user)
    ds = sorted(project.deliverables, key=lambda d: d.code)
    if dcode:
        ds = [d for d in ds if d.code == dcode.strip().upper()]
    else:
        ds = [d for d in ds if d.status != "signed"]
    items = []
    for d in ds:
        checks = ([] if manager else [("not_manager", "只有项目经理能签署")]) + quality.sign_checks(db, user, project, d)
        items.append({**_item(f"签署 {d.code}", f"{base}/docs?d={d.code}", checks),
                      "deliverable": d.code, "status": d.status})
    other = []
    refusal = intake.data_refusal(db, project)
    if refusal:
        other.append(_item("导入客户资料", f"{base}/n2-run?tab=collect&sub=docs", [("data_refusal", refusal)]))
    missing = intake.gate1_missing(db, project)
    if missing:
        other.append(_item("关口 1（启动）推进", base,
                           [("gate1_missing", f"关口 1 进入条件未齐：{'、'.join(missing)}")]))
    req = deletion.open_request(db, project.id)
    if req is not None:
        other.append(_item("发起删除申请", "/projects?tab=deletions",
                           [("deletion_open", f"本项目已有未结束的删除申请（{req.status}，应完成日期 {req.due_by}）")]))
    return {"project": project.code, "role": "项目经理" if manager else "项目成员",
            "deliverables": items, "other": other, "note": NOTE}


def my_tasks(db: Session, user: User, limit: int = 10) -> dict[str, Any]:
    """本人的待办（与“我的任务”页同一查询、同一排序），只给前 limit 条。"""
    from ..project import my_tasks as mt

    s = mt.summary(db, user)
    tasks = [{"title": t.title, "kind": mt.KINDS.get(t.kind, t.kind), "project_code": t.project_code,
              "layer": mt.LAYERS.get(t.layer, t.layer), "due": t.due.isoformat() if t.due else "",
              "situation": t.situation, "action": t.action, "minutes": t.minutes, "count": t.count,
              "blocked": t.blocked, "link": t.link} for t in s["tasks"][:limit]]
    return {"pending": s["pending"], "minutes": s["minutes"], "shown": len(tasks), "tasks": tasks,
            "layers": {v["name"]: v["count"] for v in s["layers"].values()}, "link": "/my-tasks", "note": NOTE}


# ---------- 六期 A87：查缺口与经验访谈 ----------

WHO = {"client": "客户提供", "consultant": "顾问或专家补", "agent": "Agent 自动补"}
LAYER_NAMES = {"方法": "模板与基线", "实践": "公司实践", "样例": "黄金样例", "行业参考": "行业参考"}   # B70 对账的层（依据层由 Agent 自动采集，只给条数）
INTERVIEW_MAX = 5           # 一次访谈最多几题（与产品配置 interview.max_questions 同口径）
GAPS_NOTE = ("只读查询：Agent 自动补的只告知不列；顾问或专家补的知识缺口可在对话里逐条访谈，"
             "访谈答完由用户到投料箱提交（去标识与入库由平台按投料箱流程自动处理），对话里不执行写入。")


def _match(ch: dict[str, Any], chapter: str) -> bool:
    return not chapter or chapter in ch["id"] or chapter in ch["title"]


def gaps(db: Session, project: Project, chapter: str = "", dcode: str = "") -> dict[str, Any]:
    """本项目按产品和章节的缺口与输入清单（六期 A87）。

    - 客户提供：产品配置 inputs.materials（资料清单）；严格保护资料不出现场，只列摘要卡评估项（cards.card_items）；
    - 顾问或专家补：产品配置 inputs.ask 里还没填的项（profile），本产品章节 × 槽位里没就绪、等人补的知识缺格
      （v3.3 第 4 波起与知识健康同一口径：B70 对账 reconcile，产品 × 项目行业 × 中国大陆，方法、实践层非“可用”的槽位；
      谁来补取 reconcile.FILL）；
    - Agent 自动补：依据层（法规标准，采集机自动获取）非“可用”的槽位只给条数，不列。
    chapter 按章节编号或标题关键词过滤知识缺格；dcode 按交付件过滤资料和要补的项。不调模型、不读正文、不写审计。
    """
    from ..kb import reconcile
    from ..products import config
    from ..services.indicators_v4 import _industry_of
    from ..project import cards, configs, d2pack, profile

    base = f"/project/{project.code}"
    strict = project.tier == "strict"
    dcode = dcode.strip().upper()
    try:
        product = str(configs.snapshot(db, project).get("product") or "")
    except config.CatalogError:
        product = ""
    if strict:
        client = [{"item": x, "how": "客户现场按书面同意填去标识摘要卡"} for x in cards.card_items(db, project) or []]
    else:
        client = []
        for m in d2pack._product_inputs(project).get("materials") or []:
            if not isinstance(m, dict) or not m.get("name"):
                continue
            ds = [str(x) for x in (m.get("blocks") or {}).get("deliverables") or []]
            if dcode and dcode not in ds:
                continue
            client.append({"item": str(m["name"]), "provider": str(m.get("provider") or ""),
                           "required": bool(m.get("required")), "deliverables": ds})
    vals = profile.values(db, project)
    consultant: list[dict[str, Any]] = [
        {"item": a.label, "kind": "只有你知道的", "required": a.required, "hint": a.hint,
         "deliverables": [d for d, _ in a.to], "link": base}
        for a in profile.asks(project)
        if not (vals.get(a.key) and vals[a.key].value) and (not dcode or any(d == dcode for d, _ in a.to))]
    auto = 0
    slots: list[tuple[dict[str, Any], dict[str, Any]]] = []
    eng = reconcile.Engine(db) if product else None
    if eng is not None and product in eng.demands:
        for ch in eng.run(product, _industry_of(project.industry), "CN")["chapter_list"]:
            c = {"id": ch["chapter"], "title": ch["title"]}
            if not _match(c, chapter.strip()):
                continue
            for s in ch["slots"]:
                if s["state"] == "ok":
                    continue
                if s["layer"] == "依据":
                    auto += 1
                else:
                    slots.append((c, s))
    interview = []
    for ch, s in slots:
        title = s["title"]
        consultant.append({"item": title, "kind": LAYER_NAMES[s["layer"]], "wait": reconcile.FILL[s["layer"]],
                           "state": reconcile.LABEL[s["state"]], "chapter": f"{ch['id']} {ch['title']}",
                           "required": s["required"],
                           "link": f"/kb/intake?topic={quote(title)}"})   # 六期 F2（CS7）：顾问去投料箱补，不进健康总览
        if s["layer"] == "实践" and len(interview) < INTERVIEW_MAX:   # 公司做法才访谈
            interview.append({"chapter": ch["title"], "topic": title,
                              "question": f"在“{ch['title']}”这一章，关于“{title}”：你做过的同类项目通常怎么做？"
                                          "踩过什么坑、客户常提什么异议、你会怎么应答？（不要说客户名称和机密信息）"})
    return {"project": project.code, "product": product, "tier": project.tier,
            "client": {"who": WHO["client"], "items": client, "link": f"{base}/n2-run?tab=collect&sub=docs"},
            "consultant": {"who": WHO["consultant"], "items": consultant},
            "agent": {"who": WHO["agent"], "count": auto,
                      "note": f"另有 {auto} 项法规标准缺口由 Agent 自动采集中，不需要你做" if auto else ""},
            "interview": {"questions": interview, "how": "一次只问一题，等用户答完再问下一题；全部答完后把要点整理成一段，"
                                                       "请用户到投料箱提交",
                          "link": "/kb/intake"},
            "note": GAPS_NOTE}
