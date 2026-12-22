"""六期 #1749：采集回传自动清单补“文号/标准号”列，按程序规则从标题、正文开头、文件名抽取，抽到的能过核验自动发布；
抽不到的照旧转人工，入库报告按核验没过的原因计数。"""
import hashlib
import json

import pytest
from sqlalchemy import delete, select

from app import cli
from app.core.config import get_settings
from app.core.db import SessionLocal, utcnow
from app.core.permissions import KNOWLEDGE_EXPERT
from app.kb import autopublish, doc_code, gap_pool, sources
from app.models import KbAlarm, KbGap, KbSource, KbSourceEvent, KbVersion

from .conftest import create_user

HOST = "c1749.example.gov.cn"
GP = f"https://{HOST}/law/"
ARTICLE = ("<p>第一条 为了规范示范数据安全管理，保障示范数据安全，制定本办法。本办法适用于示范行业内的数据处理活动。</p>"
           "<p>第二条 运营者应当建立数据分类分级制度，明确数据安全负责人和管理机构，落实数据安全保护责任。</p>"
           "<p>第三条 运营者应当定期开展数据安全风险评估，并向主管部门报送风险评估报告。</p>"
           "<p>第四条 本办法自公布之日起施行。</p>")


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_sample_fail_max", 1.0)

    def wipe() -> None:
        with SessionLocal() as db:
            db.execute(delete(KbGap))
            db.execute(delete(KbAlarm))
            db.execute(delete(KbSourceEvent).where(KbSourceEvent.source_id.in_(select(KbSource.id).where(KbSource.host == HOST))))
            db.execute(delete(KbSource).where(KbSource.host == HOST))
            db.commit()

    wipe()
    yield
    wipe()


@pytest.mark.parametrize(("title", "head", "filename", "want"), [
    ("网络安全等级保护基本要求（GB/T 22239-2019）", "", "", "GB/T 22239-2019"),
    ("信息安全技术 网络安全等级保护基本要求", "GB/T22239—2019 发布", "", "GB/T 22239-2019"),
    ("示范金融行业标准", "", "JR_T 0071-2020.pdf", ""),
    ("示范金融行业标准", "", "JR/T 0071.2-2020.pdf", "JR/T 0071.2-2020"),
    ("示范地方标准", "DB11/T 1234-2020 示范", "", "DB11/T 1234-2020"),
    ("国务院办公厅关于示范工作的通知（虚拟）", "国办发〔2023〕1号\n各省人民政府", "", "国办发〔2023〕1号"),
    ("示范办法", "示范部令[2020]第5号", "", "示范部令〔2020〕第5号"),
    ("示范规定", "示范部令 第 12 号 公布", "", "示范部令第12号"),
    ("示范通知（虚拟）", "各单位：请参照执行。", "notice.html", ""),
])
def test_extract_code(title, head, filename, want):
    assert doc_code.extract_code(title, head, filename) == want


def test_title_wins_over_cited_standard_in_body():
    assert doc_code.extract_code("示范要求 GB/T 35273-2020", "依据 GB/T 22239-2019 制定") == "GB/T 35273-2020"


def test_law_version_from_passed_and_last_amended_date():
    head = ("中华人民共和国示范法\n（2016年11月7日第十二届全国人民代表大会常务委员会第二十四次会议通过　"
            "根据2021年6月10日第十三届全国人民代表大会常务委员会第二十九次会议《关于修改的决定》第一次修正　"
            "根据2025年10月28日第十四届全国人民代表大会常务委员会第十八次会议《关于修改的决定》第二次修正）")
    assert doc_code.law_version(head) == "2016-11-07通过，2025-10-28修正"
    assert doc_code.law_version("没有日期") == ""


def _source(db) -> None:
    now = utcnow()
    db.add(KbSource(code="SR-C1749", name="示范部法规库（虚拟）", url=GP, host=HOST, license="公开发布",
                    authority_kind="法律", authority_level=1, status="active", created_by="t",
                    created_at=now, updated_at=now))
    db.commit()


def _batch(tmp_path, files: dict[str, bytes]):
    b = tmp_path / "batch"
    b.mkdir()
    rows = []
    for name, data in files.items():
        (b / name).write_bytes(data)
        rows.append({"file": name, "sha256": hashlib.sha256(data).hexdigest(), "url": GP + name})
    (b / "manifest.json").write_text(json.dumps({"files": rows}, ensure_ascii=False), encoding="utf-8")
    return b


def _page(h1: str, head: str = "") -> bytes:
    body = ARTICLE.replace("示范数据", h1[:4])          # 各份正文不同，免得被当成改了标题的同一份
    return (f'<html><head><meta charset="utf-8"><title>站点</title></head><body><h1>{h1}</h1>'
            f'<p>{head}</p>{body}</body></html>').encode()


LAW = ("中华人民共和国示范安全法", "（2016年11月7日第十二届全国人民代表大会常务委员会第二十四次会议通过　"
       "根据2025年10月28日第十四届全国人民代表大会常务委员会第十八次会议《关于修改的决定》修正）")


def test_publish_manifest_fills_code_and_law_version(tmp_path):
    import csv
    import io

    with SessionLocal() as db:
        _source(db)
        b = _batch(tmp_path, {"a.html": _page("示范数据安全办法（虚拟）", "国办发〔2023〕1号"),
                              "b.html": _page(*LAW), "c.html": _page("示范通知（虚拟）")})
        text, unmatched = gap_pool.publish_manifest(db, b)
    rows = {r["文件名"]: r for r in csv.DictReader(io.StringIO(text))}
    assert unmatched == []
    assert rows["a.html"]["文号/标准号"] == "国办发〔2023〕1号" and rows["a.html"]["版本"] == ""
    assert rows["b.html"]["文号/标准号"] == "" and rows["b.html"]["版本"] == "2016-11-07通过，2025-10-28修正"
    assert rows["c.html"]["文号/标准号"] == ""
    docs, _ = sources.read_manifest(text.encode())
    assert {d.file: d.code for d in docs}["a.html"] == "国办发〔2023〕1号"


def test_verify_law_without_code_needs_passed_version():
    d = sources.Doc(file="b.txt", title="中华人民共和国示范安全法", version="2016-11-07通过", url=GP + "b.html")
    assert "code" not in sources.verify(d, b"x", [], [])
    d.version = "2016"
    assert "code" in sources.verify(d, b"x", [], [])
    d.title, d.version = "示范办法（虚拟）", "2016-11-07通过"            # 不是法律：版本代替不了文号
    assert "code" in sources.verify(d, b"x", [], [])


def test_auto_manifest_end_to_end_publishes_and_counts_manual_reasons(tmp_path, capsys):
    expert = create_user((KNOWLEDGE_EXPERT,))[0]
    with SessionLocal() as db:
        _source(db)
    b = _batch(tmp_path, {"a.html": _page("示范数据安全办法（虚拟）", "国办发〔2023〕1号"),
                          "c.html": _page("示范通知（虚拟）")})
    assert cli.main(["kb-acquire-import", str(b), "--auto-manifest", "--as", expert]) == 0
    out = capsys.readouterr().out
    with SessionLocal() as db:
        got = {v.ref_document + str(v.id): v for v in db.scalars(select(KbVersion).where(KbVersion.ref_document.in_(("示范数据安全办法（虚拟）", "示范通知（虚拟）"))))}
        auto = [v for v in got.values() if v.auto_review == autopublish.PLATFORM]
        assert auto and all(v.ref_code == "国办发〔2023〕1号" for v in auto)
        assert all(v.auto_review != autopublish.PLATFORM for k, v in got.items() if k.startswith("示范通知"))
    # #1986：缺文号不再直接转人工，先交知识审核 Agent 补全
    assert "示范通知（虚拟）：自动发布 0，转人工 0，无变化 0，交 Agent 补全" in out
    assert "转人工原因" not in out
