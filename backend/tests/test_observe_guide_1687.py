"""六期 issue 1687 第 2 项：观察要点抽屉（演示 v10 2793）——按场次（观察区域）取完整要点与知识条目。

要点 = 各场提纲“现场要看”与关键控制项（同现场页 observation_points 口径，按题去重）；知识条目按题所属控制项
反查挂在该控制项上的现行条目（kb_items.control_ids，检查点编号取前三段比对），只给编号与标题，不给正文；
指定 role 只回这一场；非成员 404。"""
import secrets

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import KbItem, KbVersion, SurveyQuestion
from app.project import onsite

from .conftest import create_user, logged_in_client
from .test_onsite_a109 import ROLE, _bank, _project  # noqa: F401  （_bank：模块级自动导入题库）


def _url(code: str) -> str:
    return f"/api/projects/{code}/survey/onsite/observe-guide"


def _kb(control: str, title: str, current: bool = True) -> str:
    doc = f"KB-OG{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        it = KbItem(doc_id=doc, layer="L2", domain="OPS", product="GEN", doc_type="PIT", stage="通用",
                    capabilities=["运营"], industries=["通用"], visible_roles=["consultant"], tags=[], control_ids=[control])
        db.add(it)
        db.flush()
        v = KbVersion(item_id=it.id, version=1, status="published" if current else "draft", title=title,
                      source_type="expert")
        db.add(v)
        db.flush()
        if current:
            it.current_version_id = v.id
        db.commit()
    return doc


def _outline(monkeypatch) -> tuple[str, str]:
    """提纲由议程推出，测试库里不一定有“现场要看”的题：直接给两场提纲（真实题号），只测分组与知识条目反查。"""
    with SessionLocal() as db:
        qa, qb = db.scalars(select(SurveyQuestion.qid).order_by(SurveyQuestion.qid).limit(2)).all()

    def fake(db, project, extra=None):  # noqa: ARG001
        obs = {"qid": qa, "text": "证件号显示位数；弹窗、打印预览是否同样遮蔽", "key_control": False}
        kc = {"qid": qb, "text": "销毁登记是否与打印量对得上", "key_control": True}
        return {"cards": [{"role": ROLE, "observe": [obs], "main": [kc, {**obs, "key_control": False}]},
                          {"role": "柜面", "observe": [obs, obs], "main": []},
                          {"role": "没有观察项", "observe": [], "main": [{**kc, "key_control": False}]}]}

    monkeypatch.setattr(onsite.iplan, "outline", fake)
    return qa, qb


def test_guide_groups_points_by_session_with_kb_entries(monkeypatch):
    qa, qb = _outline(monkeypatch)
    code = _project()
    c = logged_in_client(app, create_user(("consultant",), {code: "manager"}))
    r = c.get(_url(code))
    assert r.status_code == 200, r.text
    areas = r.json()["areas"]
    assert [a["area"] for a in areas] == [ROLE, "柜面"]                       # 没有观察项的场次不列
    assert [p["qid"] for p in areas[0]["points"]] == [qa, qb] and areas[1]["count"] == 1   # 按题去重
    p = areas[0]["points"][0]
    assert p["text"] == "证件号显示位数；弹窗、打印预览是否同样遮蔽"                     # 完整要点，不加前缀
    assert areas[0]["points"][1]["key_control"] is True
    with SessionLocal() as db:
        control = db.scalar(select(SurveyQuestion.control).where(SurveyQuestion.qid == qa)) or ""
    assert p["control"] == control
    title = f"观察要点测试条目 {secrets.token_hex(3)}"
    doc = _kb(control, title)
    _kb(control, "未发布草稿不出现", current=False)
    r = c.get(_url(code), params={"role": "柜面"})
    assert [a["area"] for a in r.json()["areas"]] == ["柜面"]
    entries = r.json()["areas"][0]["points"][0]["entries"]
    assert {"doc_id": doc, "title": title} in entries
    assert all(e["title"] != "未发布草稿不出现" for e in entries)


def test_guide_non_member_404():
    code = _project()
    c = logged_in_client(app, create_user(("consultant",)))
    assert c.get(_url(code)).status_code == 404
