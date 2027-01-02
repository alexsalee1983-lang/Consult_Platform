"""#2629（#2609 驳回取数落地）：起草侧三条规则——切分硬边界与标题号校验、正文去重、原件 guard 预检整份不收。"""
import hashlib
import json
import uuid

import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import autopublish, sources
from app.models import AuditLog, KbVersion, User

from .conftest import create_user

HEAD = "文件名,名称,文号/标准号,现行状态,原网址,获取方式,sha256\n"
LONG = "运营者应当建立健全示范管理制度，明确责任部门和责任人，定期开展检查评估并记录结果，发现问题及时整改。" * 3


@pytest.fixture(autouse=True)
def _cfg(monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_sample_fail_max", 1.0)
    monkeypatch.setattr(get_settings(), "kb_sample_confidence", 0.3)


def _op():
    name = create_user(("knowledge_expert",))[0]
    with SessionLocal() as db:
        return db.scalar(select(User).where(User.username == name))


def _batch(tmp_path, rows, code="示范令第9号"):
    """rows: [(文件名, 正文)]；返回 (清单, 资料目录, {文件名: 名称})。"""
    src = tmp_path / f"src{uuid.uuid4().hex[:4]}"
    src.mkdir()
    lines, titles = [HEAD], {}
    for name, text in rows:
        title = f"示范办法{uuid.uuid4().hex[:6]}"
        titles[name] = title
        data = text.encode()
        (src / name).write_bytes(data)
        lines.append(f"{name},{title},{code},现行,https://www.example.gov.cn/9,已下载,{hashlib.sha256(data).hexdigest()}\n")
    manifest = src / "list.csv"
    manifest.write_text("".join(lines), encoding="utf-8")
    return manifest, src, titles


# ---- 1. 切分：硬边界、最近一级标题、标题号校验、句中截断并入重切 ----

def test_sub_item_takes_own_heading_not_parent():
    lines = ["一、总体要求", "坚持依法办案。", "二、持续提升未成年人检察专业化规范化水平", "（一）加强队伍建设", "配齐专门力量。",
             "（二）完善工作机制。健全衔接机制。"]
    ps = {p.clause: p for p in sources.split_notice(lines)}
    assert ps["二、（一）"].heading == "加强队伍建设" and ps["二、（一）"].text == "配齐专门力量。"
    assert ps["二、（二）"].heading == ""                       # 没有自己的短标题，不借大项标题
    assert "持续提升未成年人检察专业化规范化水平" in ps["二、（二）"].context
    assert ps["一、"].heading == "总体要求"


@pytest.mark.parametrize(("clause", "text", "ok"), [
    ("第五条", "第六条 运营者应当……。", False), ("第五条", "运营者应当……。", True),
    ("六、（五）", "（六）完善机制。", False), ("六、（五）", "（一）配齐力量。", False), ("六、（五）", "配齐力量。", True),
    ("三、", "四、其他事项。", False), ("三、", "（一）具体要求。", True), ("附件1", "一、范围。", True),
])
def test_clause_number_must_match_body(clause, text, ok):
    assert sources.clause_matches(sources.Piece(clause=clause, key_part="x", heading="", text=text)) is ok


def test_open_end_merged_into_next_and_resplit():
    ps = [sources.Piece("第一条", "1", "", "为了规范示范管理，"), sources.Piece("第二条", "2", "", "依据有关法律制定本办法。"),
          sources.Piece("第三条", "3", "", "本办法自公布之日起施行。")]
    got = sources.mend(ps)
    assert [p.clause for p in got] == ["第一条", "第三条"]
    assert got[0].text == "为了规范示范管理，第二条依据有关法律制定本办法。"


def test_split_doc_rejects_mismatched_number():
    text = "示范通知\n一、总体要求\n坚持依法办案。\n二、工作措施\n（一）二、串进来的上一项内容。\n"
    d = sources.Doc(file="n.txt", title="示范通知", code="示范发〔2026〕1号", url="https://www.gov.cn/1", mode="notice")
    entries, rejected, _ = sources.split_doc(d, text.encode())
    assert all("串进来" not in e.content.body for e in entries) or not rejected
    text = "示范通知\n一、总体要求\n坚持依法办案。\n二、工作措施\n（一）（二）错位的小项。\n（二）完善机制。\n"
    entries, rejected, _ = sources.split_doc(d, text.encode())
    assert [r for _, r in rejected] == [sources.MISMATCH]


def test_long_continuation_not_cut_mid_sentence():
    text = "甲" * 50 + "。" + "乙" * 30 + "，" + "丙" * 40
    parts = sources.split_long(text, size=100)
    assert parts[0].endswith("。") and all(len(p) <= 100 for p in parts)
    parts = sources.split_long("甲" * 60 + "，" + "乙" * 60, size=100)    # 没有句末：在逗号处切，不在字中间切
    assert parts[0].endswith("，")


# ---- 2. 去重：提交前按正文查已发布 ----

def test_duplicate_body_of_published_skipped(tmp_path):
    op = _op()
    law = f"示范办法\n第一条 {LONG}\n第二条 本办法自公布之日起施行。\n"
    m1, s1, _ = _batch(tmp_path, [("a.txt", law)])
    with SessionLocal() as db:
        r1 = autopublish.run(db, db.merge(op), m1, s1)
        assert r1.docs[0].published == 2
        law2 = law + "第三条 新增的条款内容。\n"           # 改了标题、部分同正文重提（整份相同的另由改名检测跳过）
        m2, s2, t2 = _batch(tmp_path, [("b.txt", law2)], code="示范令第10号")
        r2 = autopublish.run(db, db.merge(op), m2, s2)
        assert r2.docs[0].duplicate == 1                    # 长条款真重复，跳过
        assert r2.docs[0].published == 2                    # 短条款（施行日期）各法规常见相同，照常入库
        assert len(list(db.scalars(select(KbVersion).where(KbVersion.ref_document == t2["b.txt"])))) == 2
        log = db.scalars(select(AuditLog).where(AuditLog.action == "kb.source_publish").order_by(AuditLog.id.desc())).first()
        assert json.loads(log.detail)["duplicate"] == 1 and LONG[:10] not in log.detail


# ---- 3. 原件预检：guard 命中整份标不收、不进补全 ----

def test_original_guard_hit_whole_doc_not_taken(tmp_path, monkeypatch):
    op = _op()
    # 条款外的前言含口令：条款逐条检测过得去，补全发给网关的原件正文必然命中
    law = "示范办法\n默认管理口令：Zx9#kq2Lm8Q\n第一条 为了规范示范管理，制定本办法。\n第二条 本办法自公布之日起施行。\n"
    m, s, t = _batch(tmp_path, [("c.txt", law)], code="")
    with SessionLocal() as db:
        r = autopublish.run(db, db.merge(op), m, s)
        doc = r.docs[0]
        assert doc.route == "confidential" and doc.confidential == 2 and "整份标不收" in doc.message
        assert "Zx9#" not in doc.message
        assert list(db.scalars(select(KbVersion).where(KbVersion.ref_document == t["c.txt"]))) == []
    clean = law.replace("默认管理口令：Zx9#kq2Lm8Q\n", "")
    m, s, t = _batch(tmp_path, [("d.txt", clean)], code="")
    with SessionLocal() as db:
        r = autopublish.run(db, db.merge(op), m, s)
        assert r.docs[0].route != "confidential" and r.docs[0].confidential == 0
