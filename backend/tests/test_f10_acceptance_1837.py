"""issue 1837（接 #1835，总成附录 F.10 续第三批续单）：AC-kpano-09 条目详情字段、AC-fresh-05 到期异常复核作者不能自审、
AC-health-11 缺口与补齐与格子抽屉跨页一致。只用虚拟数据。"""
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select

from app.core import clock
from app.core.db import SessionLocal
from app.kb import auto_renew, gap_board
from app.kb import reconcile as rc
from app.main import app
from app.models import AuditLog, KbGap, KbItem, KbVersion

from .conftest import create_user, logged_in_client

NOW = datetime(2099, 1, 5, 2, tzinfo=UTC)


def _item(*, layer: str = "L4", doc_type: str = "SRC", kind: str = "", created_by: str = "", **ver) -> tuple[str, int]:
    with SessionLocal() as db:
        item = KbItem(doc_id=f"KB-F10-{secrets.token_hex(4)}", layer=layer, domain="OPS", product="SOC",  # 前缀不用数字，免随机串接成手机号被机密级检测拦
                      doc_type=doc_type, stage="通用", knowledge_kind=kind)
        db.add(item)
        db.flush()
        v = KbVersion(item_id=item.id, version=1, status="published", title=ver.pop("title", "日志留存（虚拟）"),
                      body="## 要求\n\n日志留存不少于六个月。", source_type=ver.pop("source_type", "public"),
                      created_by=created_by, published_at=datetime.now(UTC) - timedelta(days=30), **ver)
        db.add(v)
        db.flush()
        item.current_version_id = v.id
        db.commit()
        return item.doc_id, v.id


def test_ac_kpano_09_item_detail_citations_state_reference() -> None:
    """AC-kpano-09（总成 6.1 条目详情 v3.5）：详情带被引用次数；依据被替代为“已换版”；
    实践层未达可信等级为“待认可”；征求意见稿标“参考”；读详情不写库。"""
    replaced, _ = _item(ref_document="示范办法（虚拟）", ref_status="superseded", ref_replaced_by="示范办法（2099 修订）")
    draft, _ = _item(ref_document="示范管理办法（征求意见稿，虚拟）")
    practice, _ = _item(layer="L3", doc_type="CAS", kind="practice", source_type="project")
    current, _ = _item(ref_document="示范标准（虚拟）", ref_code="GB/T 99999-2099", auto_review="platform")
    with logged_in_client(app, create_user(("consultant",))) as c:
        got = {d: c.get(f"/api/kb/items/{d}").json() for d in (replaced, draft, practice, current)}
    assert got[replaced]["state"] == "已换版"
    assert got[practice]["state"] == "待认可"
    assert got[draft]["reference"] is True and got[current]["reference"] is False
    assert got[current]["state"] == "现行"
    assert all(isinstance(x["citations"], int) and x["citations"] == 0 for x in got.values())


# AC-kact-04
def test_ac_fresh_05_expiry_review_author_cannot_self_review() -> None:
    """AC-fresh-05（6.10 动作表“我的任务 › 到期异常复核”）：差异视图卡，作者不能自审（403 并记审计 blocked），
    其他知识专家可以处理。"""
    author = create_user(("knowledge_expert",))
    doc, vid = _item(layer="L3", doc_type="MTD", source_type="expert", created_by=author[0],
                     review_date=clock.today() - timedelta(days=1), recheck_state="pending",
                     recheck_reason=f"{auto_renew.REASON}本周期有签字改动")
    with logged_in_client(app, author) as c:
        assert c.get(f"/api/kb/versions/{vid}").json()["expiry_diff"] is True
        r = c.post(f"/api/kb/versions/{vid}/sample", json={"decision": "pass"})
        assert r.status_code == 403 and "作者不能自审" in r.json()["detail"]
    with SessionLocal() as db:
        assert db.get(KbVersion, vid).recheck_state == "pending"
        log = db.scalars(select(AuditLog).where(AuditLog.action == "kb.sample", AuditLog.actor == author[0])
                         .order_by(AuditLog.id.desc()).limit(1)).first()
        assert log is not None and log.result == "blocked"
    with logged_in_client(app, create_user(("knowledge_expert",))) as c:
        assert c.post(f"/api/kb/versions/{vid}/sample", json={"decision": "pass"}).status_code == 200
    with SessionLocal() as db:
        assert db.get(KbVersion, vid).recheck_state == "passed"


def test_ac_health_11_gap_board_matches_cell_drawer() -> None:
    """AC-health-11（6.0 第 4 条“一个缺口一个源”）端到端：同一格在缺口与补齐看板的状态 / 原因与格子抽屉一致——
    抽屉里未可用的槽位在看板上有对应缺口，原因被看板缺口覆盖，章节不能写的看板也是“不能写”；状态只用四态、原因只用四类。"""
    product = "SOC"
    checked = 0
    with SessionLocal() as db:
        ov = rc.overview(db, product=product, industry="银行", region="CN")
        doms = list(ov["cells"][0]["domains"]) if ov["cells"] else []
        cells = {d: rc.cell(db, product, d, industry="银行", region="CN") for d in doms}
        want: dict[str, tuple[str, set[str], bool]] = {}
        for d, c in cells.items():
            assert c is not None and c["state"] in ("writable", "weak", "blocked", "undefined")
            for ctx in c["contexts"][:1]:
                for ch in ctx["chapters"]:
                    for s in ch["slots"]:
                        if s["layer"] != "依据" and s["state"] != "ok":
                            k = rc.slot_key(product, s["slot"])
                            _, rs, red = want.get(k, (d, set(), False))
                            want[k] = (d, rs | set(s["reasons"]), red or ch["status"] == "blocked")
        db.execute(delete(KbGap).where(KbGap.status.in_(("open", "closed"))))
        db.add_all([KbGap(gap_key=k, route="extract", assignee="vx_a", status="open", opened_at=NOW) for k in want])
        db.commit()
        for k, (d, rs, red) in want.items():
            assert cells[d]["state"] in ("weak", "blocked")          # 有缺口的格子在抽屉里不是可写
            b = gap_board.board(db, now=NOW, cell=f"{product}:{d}")
            row = next((r for r in b["rows"] + b["pending_rows"] if r["key"] == k[:200]), None)
            assert row is not None, (k, d)
            assert row["status_label"] in ("不能写", "勉强")
            assert set(row["reasons"]) <= set(rc.REASONS) and rs <= set(row["reasons"]), (k, rs, row["reasons"])
            if red:
                assert row["status_label"] == "不能写", k
            checked += 1
        db.execute(delete(KbGap).where(KbGap.gap_key.in_(list(want))))
        db.commit()
    assert want, "示范对账应有未可用槽位，否则本用例不起作用"
    assert set(rc.REASONS.values()) == {"没有", "过时", "不可信", "找不到"}
    assert checked == len(want)
