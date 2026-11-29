"""五期 B31：依据变更比对收尾——B26 补漏项规则（同一文件新版本 → 旧版已被替代；多版本先后判断不了的进受影响清单
转人工），季度人工清单与自动检测对账（kb-basis-reconcile，漏项退出码 2），
依据变更结果供 A21 增量版（reg_lifecycle.changes_since）。审计不记文件名称。"""
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.cli import main as cli_main
from app.core.db import SessionLocal
from app.kb import basis_reconcile as br
from app.kb import reg_lifecycle as rl
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.models import AuditLog, KbGap, KbItem, KbVersion, User

from .conftest import create_user

TAG = uuid.uuid4().hex[:6].upper()
STD = f"GB/T 8{TAG[:4]}"
LAW = f"示范网络办法{TAG}"
NODATE = f"示范未写废止日通知{TAG}"
GONE = f"示范到期通知{TAG}"
NEWDOC = f"示范新发布条例{TAG}"
NOGAP = f"示范没人采集的规范{TAG}"
VAGUE = f"示范多版本指引{TAG}"
DAY = date(2032, 2, 1)


def _user(roles):
    name, *_ = create_user(roles)
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == name))


@pytest.fixture(scope="module")
def people():
    return {k: _user(r) for k, r in {"author": ("knowledge_expert",), "expert": ("knowledge_expert",),
                                     "admin": ("knowledge_admin",)}.items()}


def _publish(people, title, *, document, code="", version="2031", status="current", **kw):
    with SessionLocal() as db:
        u = {k: db.merge(v) for k, v in people.items()}
        m = ItemMeta(layer="L4", domain="CMP", product="GEN", doc_type="REF", stage="通用", capabilities=["管理"])
        c = VersionContent(title=title, body=f"## {title}\n\n示范条目正文。", source_type="public",
                           source_detail="公开资料：示范", ref_document=document, ref_version=version,
                           ref_status=status, ref_code=code, **kw)
        v = rv.new_item(db, u["author"], m, c)
        rv.submit(db, u["author"], v)
        rv.review(db, u["expert"], v, "content", "approve")
        rv.review(db, u["admin"], v, "compliance", "approve")
        return v.item.doc_id


@pytest.fixture(scope="module")
def lib(people):
    return {
        "std_old": _publish(people, f"{STD} 第5章", document="示范安全要求", code=f"{STD}-2019", version="2019"),
        "std_new": _publish(people, f"{STD} 第5章（新）", document="示范安全要求", code=f"{STD}-2031", version="2031"),
        "law_old": _publish(people, f"{LAW} 第一条", document=LAW, version="2020", effective_date=date(2020, 1, 1)),
        "law_new": _publish(people, f"{LAW} 第一条（修订）", document=LAW, version="2031",
                            effective_date=date(2031, 6, 1)),
        "vague1": _publish(people, f"{VAGUE} 一", document=VAGUE, version="第一版"),
        "vague2": _publish(people, f"{VAGUE} 二", document=VAGUE, version="第二版"),
        "nodate": _publish(people, f"{NODATE} 全文", document=NODATE),
        "gone": _publish(people, f"{GONE} 全文", document=GONE, repeal_date=date(2032, 1, 1)),
    }


def _cur(doc_id):
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.doc_id == doc_id))
        return db.get(KbVersion, item.current_version_id)


def _manifest(*rows: str) -> bytes:
    return ("名称,文号/标准号,版本,现行状态,替代文件,施行日期\n" + "\n".join(rows) + "\n").encode("utf-8")


def _no_deliv(monkeypatch):
    monkeypatch.setattr(rl, "_deliverable_refs", lambda db: [])


def test_doc_key_and_version_tag():
    v = KbVersion(ref_code="GB/T 22239-2019", ref_document="x", ref_version="2019")
    assert rl.doc_key(v) == rl.doc_key(KbVersion(ref_code="GB/T 22239—2008")) and rl.version_tag(v) == "2019"
    assert rl.doc_key(KbVersion(ref_document="示范办法")) == "D:示范办法"
    assert rl.version_tag(KbVersion(ref_document="示范办法", ref_version="未注明")) == ""
    assert rl.version_tag(KbVersion(ref_version="2019版")) == rl.version_tag(KbVersion(ref_version="2019")) == "2019"
    assert rl.version_tag(KbVersion(ref_version="第二版")) == "第二版"


def test_reconcile_lists_missed_rows(lib, monkeypatch, tmp_path):
    """先对账（规则跑之前）：自动检测能发现的算覆盖，发现不了的列漏项和原因；有漏项退出码 2。"""
    _no_deliv(monkeypatch)
    with SessionLocal() as db:
        db.add(KbGap(gap_key=NEWDOC, kinds={"external": 1}))
        db.commit()
    data = _manifest(f"{GONE},,2031,已废止,,",                     # 2：B26 废止日已到 → 覆盖
                     f"{NODATE},,2031,已废止,,",                   # 3：库里没写废止日 → 漏项
                     f"{LAW},,2031,现行,,",                        # 4：版本不同，新版本已入库 → 覆盖
                     f"{NEWDOC},,2032,现行,,",                     # 5：库内没有，缺口池已有 → 覆盖
                     f"{NOGAP},,2032,现行,,")                      # 6：库内没有，缺口池也没有 → 漏项
    with SessionLocal() as db:
        r = br.reconcile(db, data, DAY)
    got = {x.line: x for x in r.lines}
    assert got[2].covered and "B26" in got[2].by
    assert not got[3].covered and "废止日" in got[3].reason
    assert got[4].covered and "新版本" in got[4].by
    assert got[5].covered and "B25" in got[5].by
    assert not got[6].covered and "缺口池" in got[6].reason
    assert not r.consistent and r.counts()["missed"] == 2
    path = tmp_path / "q.csv"
    path.write_bytes(data)
    assert cli_main(["kb-basis-reconcile", str(path), "--date", DAY.isoformat()]) == 2
    with SessionLocal() as db:
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.basis_reconcile")
                       .order_by(AuditLog.id.desc())).first()
        assert NODATE not in str(a.detail) and '"missed": 2' in str(a.detail)
    assert _cur(lib["nodate"]).ref_status == "current"              # 只读，不改条目


def test_consistent_list_exits_zero(lib, tmp_path):
    path = tmp_path / "ok.csv"
    path.write_bytes(_manifest(f"{GONE},,2031,已废止,,", f"{LAW},,2031,现行,,"))
    assert cli_main(["kb-basis-reconcile", str(path), "--date", DAY.isoformat()]) == 0


def test_same_doc_new_version_supersedes_old(lib, monkeypatch):
    _no_deliv(monkeypatch)
    t0 = datetime.now(timezone.utc) - timedelta(seconds=1)
    with SessionLocal() as db:
        r = rl.run(db, DAY, only=set(lib.values()))
    ch = {c.doc_id: c for c in r.changes}
    for old, new in (("std_old", "std_new"), ("law_old", "law_new")):
        assert ch[lib[old]].new == "superseded" and ch[lib[old]].applied and "同一文件新版本" in ch[lib[old]].reason
        assert lib[new] not in ch and _cur(lib[new]).ref_status == "current"
    assert f"{STD}-2031" in _cur(lib["std_old"]).ref_replaced_by
    aff = {a.doc_id: a.kind for a in r.affected}
    assert aff[lib["vague1"]] == aff[lib["vague2"]] == rl.VERSIONS    # 先后判断不了：不改，转人工
    assert lib["vague1"] not in ch and "先后判断不了" in rl.format_report(r)
    with SessionLocal() as db:                                       # A21 接口：依据变更结果
        got = {x["doc_id"]: x for x in rl.changes_since(db, t0)}
    assert got[lib["law_old"]]["new_status"] == "superseded" and got[lib["law_old"]]["source"] == "lifecycle"
    assert got[lib["gone"]]["old_status"] == "current" and got[lib["gone"]]["new_status"] == "repealed"
    assert lib["law_new"] not in got and "body" not in got[lib["law_old"]]
    with SessionLocal() as db:
        r2 = rl.run(db, DAY, only=set(lib.values()))
    assert not r2.changes                                            # 可重复执行
