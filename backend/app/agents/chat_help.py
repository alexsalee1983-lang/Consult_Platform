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

from sqlalchemy.orm import Session

from ..models import Project, User

# 原因代号 → 解法（原因本身由平台规则给出，这里只说去哪里处理）
FIX = {
    "not_manager": "签署只能由本项目项目经理完成；请联系项目经理，或在“我的任务”里看是否有你能先做的事",
    "signed": "已签署，无需再签；要改动请在交付件页生成更正版 / 增量版",
    "write_sign_separation": "在交付件审阅页请原因里列出的另一位项目经理复核这些章的当前版本，或由那位项目经理签署",
    "contract_missing": "在立项页上传正式合同并核对要点卡，合同签署后再签 D8",
    "gate1_missing": "在立项页补齐原因里列出的关口 1 进入条件（核对要点卡、登记授权签署、先行启动确认）",
    "merged": "在交付件页先发起质量评审并处理评审问题，评审 0 问题后再核对与签署",
    "not_submitted": "顾问审核完成后在交付件页“提交签署”（提交前门禁要通过）",
    "stale": "提交后有修改：在交付件页重新发起质量评审，通过后重新提交签署",
    "gate": "在交付件页处理评审阻断项（可用一键修订），或由项目经理写理由驳回评审提出的阻断",
    "data_refusal": "在立项页的授权台账登记已签的授权（或处理档位确认卡），之后才能导入客户资料",
    "deletion_open": "删除申请由咨询业务负责人在“删除确认”页确认或撤销；未结束前不能再发起新的删除申请",
}
NOTE = "只读查询：解法里的操作请到对应页面完成，对话里不执行写入。"


def _item(what: str, link: str, checks: list[tuple[str, str]]) -> dict[str, Any]:
    return {"what": what, "blocked": bool(checks), "link": link,
            "reasons": [{"kind": k, "reason": r, "fix": FIX.get(k, "")} for k, r in checks]}


def why_blocked(db: Session, user: User, project: Project, dcode: str = "") -> dict[str, Any]:
    """本人在本项目里被拦的事与解法。dcode 给了只看那一份交付件（不存在返回空列表），没给看全部未签交付件。"""
    from ..project import deletion, intake, quality

    base = f"/project/{project.code}"
    manager = quality._is_manager(db, project, user)
    ds = sorted(project.deliverables, key=lambda d: d.code)
    if dcode:
        ds = [d for d in ds if d.code == dcode.strip().upper()]
    else:
        ds = [d for d in ds if d.status != "signed"]
    items = []
    for d in ds:
        checks = ([] if manager else [("not_manager", "只有项目经理能签署")]) + quality.sign_checks(db, user, project, d)
        items.append({**_item(f"签署 {d.code}", f"{base}/deliverables/{d.code}", checks),
                      "deliverable": d.code, "status": d.status})
    other = []
    refusal = intake.data_refusal(db, project)
    if refusal:
        other.append(_item("导入客户资料", f"{base}/input", [("data_refusal", refusal)]))
    missing = intake.gate1_missing(db, project)
    if missing:
        other.append(_item("关口 1（启动）推进", base,
                           [("gate1_missing", f"关口 1 进入条件未齐：{'、'.join(missing)}")]))
    req = deletion.open_request(db, project.id)
    if req is not None:
        other.append(_item("发起删除申请", "/deletions",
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
