"""六期 issue 2365（总成 2.12 第 3 条“一个事实一个源”）：交付件清单只认 交付管理 › 交付件表。

交付件表不列项目经理已确认整份去掉的交付件（五期 A57 dropped）；结项材料（未签清单）与归档包数量是只读引用，
必须与交付件表同数：去掉的那份既不算进“终版交付件 N 份”，也不当作“未签”挡结项。只用虚拟客户。
"""
from __future__ import annotations

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Customization, Project

from .test_retro import pm  # noqa: F401  （夹具复用）


def test_closeout_counts_match_deliverable_table(pm):  # noqa: F811
    code, c, _ = pm
    table = [d for d in c.get(f"/api/projects/{code}").json()["deliverables"] if not d["dropped"]]
    assert len(table) >= 2
    gone = table[-1]["code"]
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        db.add(Customization(project_id=p.id, source="d1", kind="structure", action="drop", deliverable_code=gone,
                             text="整份去掉", status="active", created_by="u"))
        db.commit()
    table = [d for d in c.get(f"/api/projects/{code}").json()["deliverables"] if not d["dropped"]]
    s = c.get(f"/api/projects/{code}/closeout").json()
    assert s["archive"]["deliverables_total"] == len(table)
    assert gone not in {u["code"] for u in s["unsigned"]}
    assert {u["code"] for u in s["unsigned"]} <= {d["code"] for d in table}
