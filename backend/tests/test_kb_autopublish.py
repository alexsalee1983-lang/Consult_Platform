"""依据原文自动核验发布（二期 B10）：核验通过的平台自动发布并抽检，没通过的转人工；抽检问题率超标暂停。"""
import hashlib
import json
import uuid

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import autopublish, sources
from app.kb import review as rv
from app.models import AuditLog, KbItem, KbVersion, User

from .conftest import create_user, logged_in_client

LAW = "示范条例\n第一条 为了规范示范管理，制定本条例。\n第二条 运营者应当建立管理制度。\n第三条 本条例自公布之日起施行。\n"
SKIP = "示范条例\n第一条 为了规范示范管理，制定本条例。\n第二条 运营者应当建立管理制度。\n第四条 跳号的条文。\n"
LEAK = ("示范条例\n第一条 为了规范示范管理，制定本条例。\n第二条 默认管理口令：Zx9#kq2Lm8Q，应当在上线前修改。\n"
        "第三条 本条例自公布之日起施行。\n")
HEAD = "文件名,名称,文号/标准号,现行状态,原网址,获取方式,sha256\n"


@pytest.fixture(autouse=True)
def _never_suspended(monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_sample_fail_max", 1.0)     # 其他用例留下的抽检结果不影响
    monkeypatch.setattr(get_settings(), "kb_sample_confidence", 0.3)   # 3 条的小批只抽 1 条（B20 统计抽样量另测）


def _users():
    names = [create_user(("knowledge_expert",))[0] for _ in range(2)]
    with SessionLocal() as db:
        return [db.scalar(select(User).where(User.username == n)) for n in names]


def _batch(tmp_path, rows):
    """rows: [(文件名, 正文, 改动)]；返回 (清单, 资料目录, {文件名: 名称})。"""
    src = tmp_path / "src"
    src.mkdir()
    lines, titles = [HEAD], {}
    for name, text, change in rows:
        title = f"示范条例{uuid.uuid4().hex[:6]}"
        titles[name] = title
        text = text.replace("第一条 ", f"第一条 （{title}）", 1)    # 各份正文不同，免得被判成改名（renamed_from）
        data = text.encode()
        (src / name).write_bytes(data)
        row = {"code": "示范令第1号", "url": "https://www.example.gov.cn/1", "sha": hashlib.sha256(data).hexdigest(),
               **change}
        lines.append(f"{name},{title},{row['code']},现行,{row['url']},已下载,{row['sha']}\n")
    manifest = tmp_path / "list.csv"
    manifest.write_text("".join(lines), encoding="utf-8")
    return manifest, src, titles


def _versions(db, title):
    return list(db.scalars(select(KbVersion).where(KbVersion.ref_document == title).order_by(KbVersion.id)))


def test_verify_rules():
    d = sources.Doc(file="a.txt", title="示范条例", code="示范令第1号", url="https://flk.npc.gov.cn/x",
                    sha256=hashlib.sha256(LAW.encode()).hexdigest())
    entries, rejected, _ = sources.split_doc(d, LAW.encode())
    assert sources.verify(d, LAW.encode(), entries, rejected) == []
    bad = sources.Doc(file="a.txt", title="示范条例", url="https://example.com.cn.evil.com/gov.cn", sha256="00")
    assert sources.verify(bad, LAW.encode(), entries, rejected) == ["official_source", "sha256", "code"]
    assert not sources.is_official("ftp://www.gov.cn/x") and sources.is_official("http://csrc.nist.gov/pubs")
    with sources.official_whitelist(("https://gov.za/", "https://gov.my/", "https://sso.agc.gov.sg/",
                                      "https://www.elegislation.gov.hk/")):     # #2186：口径即登记的正式来源
        assert sources.is_official("https://www.gov.za/a") and sources.is_official("https://lom.agc.gov.my/x")
        assert sources.is_official("https://sso.agc.gov.sg/Act/CA2018")
        assert sources.is_official("https://www.elegislation.gov.hk/hk/cap486")
    assert not sources.is_official("https://gov.za.evil.com/a") and not sources.is_official("https://196.188.1.2/x")
    gap = sources.Doc(file="b.txt", title="示范条例", code="示范令第1号", url="https://www.gov.cn/1",
                      sha256=hashlib.sha256(SKIP.encode()).hexdigest())
    e2, r2, _ = sources.split_doc(gap, SKIP.encode())
    assert sources.verify(gap, SKIP.encode(), e2, r2) == ["continuous"]       # 第四条跳号，没切出来


def test_publish_sample_and_manual(tmp_path):
    op, checker = _users()
    manifest, src, titles = _batch(tmp_path, [("ok.txt", LAW, {}), ("bad.txt", LAW, {"sha": "0" * 64}),
                                              ("gap.txt", SKIP, {})])
    with SessionLocal() as db:
        r = autopublish.run(db, db.merge(op), manifest, src)
        assert [(d.published, d.manual, d.failed) for d in r.docs] == [(3, 0, []), (0, 0, ["sha256"]),
                                                                         (0, 2, ["continuous"])]
        assert r.docs[1].route == "recollect"             # issue 1986：sha 不一致退回重采，不进人工队列
        ok = _versions(db, titles["ok.txt"])
        assert {(v.status, v.auto_review) for v in ok} == {("published", "platform")}
        assert [(x.reviewer, x.review_role) for x in ok[0].reviews] == [("platform", "platform")]
        assert _versions(db, titles["bad.txt"]) == []
        assert len(r.sampled) == 1 and sum(v.sample_state == "pending" for v in ok) == 1
        logs = db.scalars(select(AuditLog).where(AuditLog.action == "kb.auto_publish")
                          .order_by(AuditLog.id.desc()).limit(3)).all()
        assert all(titles["ok.txt"] not in str(x.detail) and "制定本条例" not in str(x.detail) for x in logs)
        again = autopublish.run(db, db.merge(op), manifest, src)          # 原件没变：跳过
        assert again.docs[0].unchanged == 3 and again.docs[0].published == 0 and again.docs[1].manual == 0

        target = next(v for v in ok if v.sample_state == "pending")
        with pytest.raises(rv.ReviewError, match="不能抽检自己导入的版本"):
            autopublish.sample_check(db, db.merge(op), target, "pass")
        with pytest.raises(rv.ReviewError, match="写明问题"):
            autopublish.sample_check(db, db.merge(checker), target, "fail", "")
        assert autopublish.sample_check(db, db.merge(checker), target, "pass").sample_state == "passed"
        with pytest.raises(rv.ReviewError, match="已经抽检过"):
            autopublish.sample_check(db, db.merge(checker), target, "fail", "条文与原件不一致")


def test_suspended_when_fail_rate_high(tmp_path, monkeypatch):
    op, checker = _users()
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    first, src1, t1 = _batch(tmp_path / "a", [("ok.txt", LAW, {})])
    with SessionLocal() as db:
        autopublish.run(db, db.merge(op), first, src1)
        v = _versions(db, t1["ok.txt"])[0]
        autopublish.sample_check(db, db.merge(checker), v, "fail", "条文与原件不一致")
        assert v.sample_state == "failed" and v in autopublish.sample_queue(db)
        monkeypatch.setattr(get_settings(), "kb_sample_fail_max", 0.0)
        second, src2, t2 = _batch(tmp_path / "b", [("ok.txt", LAW, {})])
        r = autopublish.run(db, db.merge(op), second, src2)
        assert r.suspended and r.docs[0].manual == 3 and r.docs[0].published == 0
        assert {x.status for x in _versions(db, t2["ok.txt"])} == {"in_review"}
        monkeypatch.setattr(get_settings(), "kb_sample_fail_max", 1.0)
        monkeypatch.setattr(get_settings(), "kb_src_auto_publish", False)
        assert autopublish.suspended(db) == "KB_SRC_AUTO_PUBLISH=false"


def test_rejected_clause_does_not_block_rest(tmp_path, monkeypatch):
    """负责人 2026-11-16：机密级检测退回的条款不入库，同一份其余条款照常自动发布，按更高比例抽检。"""
    op = _users()[0]
    monkeypatch.setattr(get_settings(), "kb_sample_rate_src", 0.0)
    monkeypatch.setattr(get_settings(), "kb_sample_rate_src_partial", 1.0)
    manifest, src, titles = _batch(tmp_path, [("leak.txt", LEAK, {})])
    with SessionLocal() as db:
        r = autopublish.run(db, db.merge(op), manifest, src)
        d = r.docs[0]
        assert (d.published, d.manual, d.rejected, d.failed) == (2, 0, 1, [])
        vs = _versions(db, titles["leak.txt"])
        assert len(vs) == 2 and {v.status for v in vs} == {"published"}
        assert all("Zx9#kq2Lm8Q" not in v.body for v in vs)
        assert len(r.sampled) == 2 and all(v.sample_state == "pending" for v in vs)


def test_renamed_title_not_duplicated(tmp_path, monkeypatch):
    """清单只改了标题（编号随标题变）：正文与库里另一份逐条相同 → 整份跳过并提示，不重复入库（#160 测试发现）。"""
    op = _users()[0]
    monkeypatch.setattr(get_settings(), "kb_sample_rate_src", 0.0)
    manifest, src, titles = _batch(tmp_path, [("law.txt", LAW, {})])
    old = titles["law.txt"]
    with SessionLocal() as db:
        assert autopublish.run(db, db.merge(op), manifest, src).docs[0].published == 3
    text = manifest.read_text(encoding="utf-8").replace(f",{old},", f",{old}（原文名）,")
    manifest.write_text(text, encoding="utf-8")
    with SessionLocal() as db:
        d = autopublish.run(db, db.merge(op), manifest, src).docs[0]
        assert (d.published, d.manual) == (0, 0) and old in d.message and "改了标题" in d.message
        assert _versions(db, f"{old}（原文名）") == []
    # 正文有一条不同（例如修正后的新文本）就不算改名，照常发布
    (src / "law.txt").write_text((src / "law.txt").read_text(encoding="utf-8").replace("管理制度", "管理制度和应急预案"),
                                 encoding="utf-8")
    data = (src / "law.txt").read_bytes()
    lines = manifest.read_text(encoding="utf-8").splitlines(keepends=True)
    lines[1] = lines[1].rsplit(",", 1)[0] + "," + hashlib.sha256(data).hexdigest() + "\n"
    manifest.write_text("".join(lines), encoding="utf-8")
    with SessionLocal() as db:
        d = autopublish.run(db, db.merge(op), manifest, src).docs[0]
        assert d.published == 3 and not d.message.startswith("条款正文")


def test_samples_api(tmp_path):
    from app.main import app

    acct = create_user(("knowledge_expert",))
    checker = logged_in_client(app, acct)
    op = _users()[0]
    manifest, src, titles = _batch(tmp_path, [("ok.txt", LAW, {})])
    with SessionLocal() as db:
        r = autopublish.run(db, db.merge(op), manifest, src)
        vid = db.scalar(select(KbItem).where(KbItem.doc_id == r.sampled[0])).current_version_id
    got = checker.get("/api/kb/samples").json()
    assert vid in [x["id"] for x in got["items"]] and "suspended" in got
    item = next(x for x in got["items"] if x["id"] == vid)
    assert item["auto_review"] == "platform" and item["sample_state"] == "pending"
    res = checker.post(f"/api/kb/versions/{vid}/sample", json={"decision": "pass"})
    assert res.status_code == 200 and res.json()["sample_state"] == "passed"
    consultant = logged_in_client(app, create_user(("consultant",)))
    assert consultant.get("/api/kb/samples").status_code == 403


def test_overseas_official_hosts():
    wl = ("https://jdih.komdigi.go.id/", "https://www.pcpd.org.hk/", "https://egazette.gov.sg/", "https://vbpl.vn/",
          "https://ratchakitcha.soc.go.th/")                                   # #2186：境外来源同样先登记为正式来源
    with sources.official_whitelist(wl):
        assert sources.is_official("https://jdih.komdigi.go.id/produk_hukum/view/id/832")
        assert sources.is_official("https://www.pcpd.org.hk/x.pdf") and sources.is_official("https://egazette.gov.sg/a")
        assert not sources.is_official("https://legis-palop.org/x") and not sources.is_official("https://evilvbpl.vn/x")
        assert sources.is_official("https://ratchakitcha.soc.go.th/documents/1.pdf") and not sources.is_official("https://soc.go.th/x")
    assert "网页原件sha256" in sources.COLUMNS["sha256"]   # batch13 清单的列名


def _remanifest(manifest, titles, url):
    """同一批原件、同名清单，只改原网址（batch17：上一轮原网址为空，补网址后重跑）。"""
    lines = manifest.read_text(encoding="utf-8").splitlines()
    out = [lines[0]] + [",".join(c[:4] + [url] + c[5:]) for c in (x.split(",") for x in lines[1:])]
    manifest.write_text("\n".join(out) + "\n", encoding="utf-8")


def test_supersede_pending(tmp_path):
    """四期 A46：补网址后重跑，只作废切条自动生成、无人工动作的在审旧版；已发布、人工动过的不动；幂等。"""
    from app.models import KbReview

    op, checker = _users()
    law = LAW.replace("运营者应当建立管理制度", "主管部门应当定期公布名录")    # 不与其他用例的检索词重合（共享库检索前 50）
    manifest, src, titles = _batch(tmp_path, [("a.txt", law, {"url": ""}), ("b.txt", law, {"url": ""}),
                                              ("c.txt", law, {})])
    with SessionLocal() as db:
        first = autopublish.run(db, db.merge(op), manifest, src)
        assert [(d.published, d.manual) for d in first.docs] == [(0, 3), (0, 3), (3, 0)]
        touched = _versions(db, titles["b.txt"])[0]                    # b 有一条人工审核意见
        db.add(KbReview(version_id=touched.id, reviewer=checker.username, review_role="content",
                        decision="approve", comment="核对过"))
        db.commit()
        _remanifest(manifest, titles, "https://www.example.gov.cn/1")
        rerun = autopublish.run(db, db.merge(op), manifest, src)       # 不带 --supersede-pending：照旧跳过
        assert rerun.docs[0].published == 0 and len(rerun.docs[0].skipped) == 3

        dry = autopublish.supersede_pending(db, db.merge(op), manifest, src, apply=False)
        assert [(o.superseded, o.skip_published, o.skip_human) for o in dry] == [(3, 0, 0), (2, 0, 1), (0, 3, 0)]
        assert {v.status for v in _versions(db, titles["a.txt"])} == {"in_review"}      # dry-run 不改库

        done = autopublish.supersede_pending(db, db.merge(op), manifest, src, apply=True)
        assert [o.superseded for o in done] == [3, 2, 0]
        a = _versions(db, titles["a.txt"])
        assert {v.status for v in a} == {"rejected"}
        comments = {r.comment for r in db.query(KbReview).filter(KbReview.version_id == a[0].id)}
        assert autopublish.SUPERSEDE_REASON in comments    # 直接查库：关系集合可能是首轮缓存
        assert touched.status == "in_review"
        assert {v.status for v in _versions(db, titles["c.txt"])} == {"published"}    # 已发布的不作废
        log = db.scalars(select(AuditLog).where(AuditLog.action == "kb.source_supersede")
                         .order_by(AuditLog.id.desc())).first()
        detail = json.loads(log.detail)
        assert detail["superseded"] == 5 and detail["skip_human"] == 1 and len(detail["sources"]) == 3
        assert titles["a.txt"] not in str(log.detail) and "制定本条例" not in str(log.detail)

        again = autopublish.run(db, db.merge(op), manifest, src)       # 作废后新版自动发布
        assert [(d.published, d.manual) for d in again.docs[:2]] == [(3, 0), (2, 0)]
        assert [v.status for v in _versions(db, titles["a.txt"])] == ["rejected"] * 3 + ["published"] * 3
        twice = autopublish.supersede_pending(db, db.merge(op), manifest, src, apply=True)   # 幂等
        assert [o.superseded for o in twice] == [0, 0, 0]
        assert [o.skip_published for o in twice] == [3, 2, 3] and twice[1].skip_human == 1


def test_supersede_pending_existing_platform_review(tmp_path):
    """#1615：在审旧版已有平台核验意见（platform/platform）时作废不撞唯一约束，改写该意见为作废。"""
    from app.models import KbReview

    op, _ = _users()
    law = LAW.replace("运营者应当建立管理制度", "监管机构应当发布实施细则")
    manifest, src, titles = _batch(tmp_path, [("a.txt", law, {"url": ""})])
    with SessionLocal() as db:
        autopublish.run(db, db.merge(op), manifest, src)
        old = _versions(db, titles["a.txt"])
        for v in old:
            if db.scalar(select(KbReview).where(KbReview.version_id == v.id, KbReview.reviewer == autopublish.PLATFORM,
                                                KbReview.review_role == autopublish.PLATFORM)) is None:
                db.add(KbReview(version_id=v.id, reviewer=autopublish.PLATFORM, review_role=autopublish.PLATFORM,
                                decision="approve", comment="平台核验"))
        db.commit()
        _remanifest(manifest, titles, "https://www.example.gov.cn/2")
        done = autopublish.supersede_pending(db, db.merge(op), manifest, src, apply=True)
        assert done[0].superseded == 3
        for v in _versions(db, titles["a.txt"]):
            assert v.status == "rejected"
            rows = list(db.scalars(select(KbReview).where(KbReview.version_id == v.id,
                                                          KbReview.reviewer == autopublish.PLATFORM,
                                                          KbReview.review_role == autopublish.PLATFORM)))
            assert len(rows) == 1 and rows[0].decision == "reject" and rows[0].comment == autopublish.SUPERSEDE_REASON


def test_supersede_pending_cli(tmp_path, capsys):
    """四期 A46：命令行默认 dry-run 不改库；--yes 作废后接着按新清单重跑；缺文件、切不出条文的按来源列出原因。"""
    from app import cli

    op, _ = _users()
    law = LAW.replace("运营者应当建立管理制度", "主管部门应当按期公布名单")
    manifest, src, titles = _batch(tmp_path, [("a.txt", law, {"url": ""}), ("new.txt", law, {}),
                                              ("bad.txt", "没有任何条文的说明。\n", {})])
    with SessionLocal() as db:
        autopublish.run(db, db.merge(op), manifest, src)
    (src / "new.txt").unlink()
    _remanifest(manifest, titles, "https://www.example.gov.cn/1")
    with manifest.open("a", encoding="utf-8") as f:                  # 库里还没有的新来源：计入“其他”
        f.write(f"fresh.txt,示范条例{uuid.uuid4().hex[:6]},示范令第1号,现行,https://www.example.gov.cn/1,已下载,"
                f"{hashlib.sha256(law.encode()).hexdigest()}\n")
    (src / "fresh.txt").write_bytes(law.encode())
    base = ["kb-source-publish", str(manifest), "--dir", str(src), "--as", op.username, "--supersede-pending"]
    assert cli.main(base) == 0
    out = capsys.readouterr().out
    assert "将作废 3" in out and "文件不存在" in out and "dry-run" in out
    with SessionLocal() as db:
        assert {v.status for v in _versions(db, titles["a.txt"])} == {"in_review"}
    cli.main(base + ["--yes"])
    out = capsys.readouterr().out
    assert "已作废 3" in out and "合计：已作废 3" in out
    with SessionLocal() as db:
        assert sorted(v.status for v in _versions(db, titles["a.txt"])) == ["published"] * 3 + ["rejected"] * 3


def test_sample_stats_excludes_superseded(tmp_path, monkeypatch):
    """#1675：被作废（来源信息补全后重跑）的旧版不再占抽检窗口；人工驳回的失败样本照算，门禁不放松。"""
    from app.models import KbReview

    op, checker = _users()
    monkeypatch.setattr(autopublish, "RECENT_SAMPLES", 3)
    monkeypatch.setattr(get_settings(), "kb_sample_fail_max", 0.5)
    law = LAW.replace("运营者应当建立管理制度", "检查机构应当保存抽检记录")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    m1, s1, t1 = _batch(tmp_path / "a", [("ok.txt", law, {})])
    m2, s2, t2 = _batch(tmp_path / "b", [("ok.txt", law, {})])
    with SessionLocal() as db:
        autopublish.run(db, db.merge(op), m1, s1)
        autopublish.run(db, db.merge(op), m2, s2)
        good, bad = _versions(db, t1["ok.txt"]), _versions(db, t2["ok.txt"])
        assert len(good) == len(bad) == 3 and {v.auto_review for v in good + bad} == {"platform"}
        for v in good:
            v.sample_state = "passed"
        for v in bad:
            v.sample_state, v.status = "failed", "in_review"
        db.commit()
        s = autopublish.sample_stats(db)
        assert (s["checked"], s["failed"], s["suspended"]) == (3, 3, True)
        for v in bad:                                       # 与 supersede_pending 落库的状态一致
            v.status = "rejected"
            db.query(KbReview).filter(KbReview.version_id == v.id).delete()
            db.add(KbReview(version_id=v.id, reviewer=autopublish.PLATFORM, review_role=autopublish.PLATFORM,
                            decision="reject", comment=autopublish.SUPERSEDE_REASON))
        db.commit()
        s = autopublish.sample_stats(db)
        assert (s["checked"], s["failed"], s["suspended"]) == (3, 0, False)
        human = bad[-1]                                     # 人工驳回的失败样本不是作废，仍计入
        db.query(KbReview).filter(KbReview.version_id == human.id).delete()
        db.add(KbReview(version_id=human.id, reviewer=checker.username, review_role="content",
                        decision="reject", comment="条文与原件不一致"))
        db.commit()
        s = autopublish.sample_stats(db)
        assert (s["checked"], s["failed"]) == (3, 1)


def test_retired_item_skipped_rest_imported(tmp_path, monkeypatch, capsys):
    """#2100：回传批次里有一份的条目已下线 → 这份记“已下线跳过”（审计只记条目编号），同批其余照常入库，命令返回 0。"""
    from app import cli

    op = _users()[0]
    monkeypatch.setattr(get_settings(), "kb_sample_rate_src", 0.0)
    manifest, src, titles = _batch(tmp_path, [("old.txt", LAW, {})])
    with SessionLocal() as db:
        autopublish.run(db, db.merge(op), manifest, src)
        old = _versions(db, titles["old.txt"])
        for v in old:
            v.item.retired = True
        doc_ids = {v.item.doc_id for v in old}
        db.commit()
    (src / "old.txt").write_text((src / "old.txt").read_text(encoding="utf-8").replace("管理制度", "管理制度和应急预案"),
                                 encoding="utf-8")                          # 要修订已下线条目
    lines = manifest.read_text(encoding="utf-8").splitlines(keepends=True)
    lines[1] = lines[1].rsplit(",", 1)[0] + "," + hashlib.sha256((src / "old.txt").read_bytes()).hexdigest() + "\n"
    fresh = f"示范条例{uuid.uuid4().hex[:6]}"
    data = LAW.replace("第一条 ", f"第一条 （{fresh}）", 1).encode()
    (src / "new.txt").write_bytes(data)
    lines.append(f"new.txt,{fresh},示范令第1号,现行,https://www.example.gov.cn/1,已下载,{hashlib.sha256(data).hexdigest()}\n")
    manifest.write_text("".join(lines), encoding="utf-8")
    rc = cli.main(["kb-source-publish", str(manifest), "--dir", str(src), "--as", op.username])
    out = capsys.readouterr().out
    assert rc == 0 and "已下线跳过 1" in out and "无变化 2" in out    # 只有改了内容的那条要修订
    with SessionLocal() as db:
        assert [v.status for v in _versions(db, fresh)] == ["published"] * 3
        assert len(_versions(db, titles["old.txt"])) == 3                      # 已下线条目不建新版本
        rows = list(db.scalars(select(AuditLog).where(AuditLog.action == "kb.import_retired_skip")
                               .order_by(AuditLog.id.desc()).limit(1)))
        assert {json.loads(r.detail)["doc_id"] for r in rows} <= doc_ids
        assert all("管理制度" not in r.detail for r in rows)


def test_single_entry_review_error_skipped_rest_published(tmp_path, monkeypatch):
    """#2099：某条导入时抛 ReviewError / MetaError → 只这条记跳过并回滚，同份、同批其余照常入库，不拖垮整片。"""
    from app.kb import importer
    from app.kb.meta import MetaError

    op = _users()[0]
    monkeypatch.setattr(get_settings(), "kb_sample_rate_src", 0.0)
    manifest, src, titles = _batch(tmp_path, [("a.txt", LAW, {}), ("b.txt", LAW, {})])
    real, seen = importer.import_entry, []

    def flaky(db, user, e, *a, **k):
        seen.append(e.key)
        if len(seen) == 1:
            raise rv.ReviewError(409, "这个条目已有未完成的草稿或待审版本，请先处理它")
        if len(seen) == 4:
            raise MetaError("条目已下线，不能再修订")
        return real(db, user, e, *a, **k)

    monkeypatch.setattr(importer, "import_entry", flaky)
    with SessionLocal() as db:
        r = autopublish.run(db, db.merge(op), manifest, src)
        assert sum(d.published for d in r.docs) == 4
        skipped = [s for d in r.docs for s in d.skipped]
        assert len(skipped) == 2 and any("请先处理它" in s for s in skipped) and any("已下线" in s for s in skipped)
        assert [v.status for v in _versions(db, titles["a.txt"])] == ["published"] * 2
        assert [v.status for v in _versions(db, titles["b.txt"])] == ["published"] * 2
