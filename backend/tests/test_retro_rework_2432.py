"""#2432：retro_summary 加返工轮次、回流时效（工序 v2 6.14 ②、v10 p59-wrapup）。

- rework：每份已提交过的交付件平均被退回次数（sign_offs.action=return，同季度评审“返工次数”口径）；
  没有提交过的交付件不计；没有样本 avg_rounds=None、materials=0。
- backflow：客户会议（启动会 / 中期汇报 / 方案评审会 / 结项汇报会 / 月度例会）会后到一键提交回流（reflowed_at）的平均天数；
  会议日期取 day，没有取建会时间；没有提交回流的不计；没有样本 avg_days=None、count=0。只出数字。
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import select

from app.core.db import SessionLocal
from app.models import Deliverable, Meeting, Project, SignOff

from .test_retro import pm  # noqa: F401  （夹具复用）


def _t(d: int) -> datetime:
    return datetime(2026, 3, d, 9, tzinfo=timezone.utc)


def _seed(code: str) -> None:
    with SessionLocal() as db:
        p = db.scalar(select(Project).where(Project.code == code))
        ds = []
        for c in ("D4", "D5"):
            d = db.scalar(select(Deliverable).where(Deliverable.project_id == p.id, Deliverable.code == c))
            if d is None:
                d = Deliverable(project_id=p.id, code=c, title=c)
                db.add(d)
                db.flush()
            ds.append(d)
        d4, d5 = ds
        # D4 提交两次退回两次后签署；D5 提交一次退回一次 → (2 + 1) / 2 = 1.5
        acts = [(d4, "submit"), (d4, "return"), (d4, "submit"), (d4, "return"), (d4, "submit"), (d4, "sign"),
                (d5, "submit"), (d5, "return")]
        db.add_all([SignOff(project_id=p.id, deliverable_id=d.id, action=a, revision=1, actor="u") for d, a in acts])
        db.add_all([
            Meeting(project_id=p.id, kind="kickoff", created_by="u", created_at=_t(1), reflowed_at=_t(3)),   # 2 天
            Meeting(project_id=p.id, kind="midterm", created_by="u", created_at=_t(1), day=date(2026, 3, 5),
                    reflowed_at=_t(10)),                                                                    # 5 天
            Meeting(project_id=p.id, kind="review", created_by="u", created_at=_t(2)),                      # 未提交不计
            Meeting(project_id=p.id, kind="interview", created_by="u", created_at=_t(2), reflowed_at=_t(9)),  # 调研场次不计
        ])
        db.commit()


def test_rework_and_backflow_with_data(pm):  # noqa: F811
    code, c, m = pm
    _seed(code)
    for client in (c, m):
        s = client.get(f"/api/projects/{code}/closeout").json()["retro_summary"]
        assert s["rework"] == {"avg_rounds": 1.5, "materials": 2}
        assert s["backflow"] == {"avg_days": 3.5, "count": 2}


def test_rework_and_backflow_without_data(pm):  # noqa: F811
    code, c, _ = pm
    s = c.get(f"/api/projects/{code}/closeout").json()["retro_summary"]
    assert s["rework"] == {"avg_rounds": None, "materials": 0}
    assert s["backflow"] == {"avg_days": None, "count": 0}
