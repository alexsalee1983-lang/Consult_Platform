"""六期 #1295：缺文号依据原文批量处理（#1288 负责人 12-12 拍板）——法律文号可空例外、征求意见稿标参考、
按条目处理清单补文号 / 更正依据文件名 / 下线，dry-run 不写库、可复跑。"""
from __future__ import annotations

import argparse
import uuid

import pytest
from sqlalchemy import select

from app import cli
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import authority, importer, prereview, ref_backfill, sources
from app.models import AuditLog, KbItem, KbVersion

from . import test_kb_agent_review as ar

lib, model = ar.lib, ar.model
URL = "https://law.example.gov.cn/p1295/"


@pytest.fixture(autouse=True)
def _prereview_only(monkeypatch):
    """本文件测依据原文平台初审（程序规则）；#2506 SRC 交 Agent 的路径见 test_kb_src_agent。"""
    monkeypatch.setattr(get_settings(), "kb_src_agent_review", False)


def _src(db, author, title: str, code: str = "", version: str = "2030") -> KbVersion:
    d = sources.Doc(file="s.txt", title=title, code=code, version=version, url=URL + uuid.uuid4().hex[:6])
    e = sources.split_doc(d, "第一条 为了示范补号，制定本规定。\n第二条 运营者应当建立台账。\n".encode())[0][0]
    r = importer.import_entry(db, db.merge(author), e, submit=True)
    return db.get(KbVersion, r.version_id)


def _failed(v: KbVersion) -> list[str]:
    return prereview._reviewed(v).findings["rules_failed"]


def test_is_law_and_reference():
    assert prereview.is_law("中华人民共和国网络安全法")
    assert prereview.is_law("《中华人民共和国密码法》（2019年修订）")
    assert not prereview.is_law("中华人民共和国电信条例") and not prereview.is_law("网络安全审查办法")
    doc = "国家互联网信息办公室关于《个人信息出境标准合同规定（征求意见稿）》公开征求意见的通知"
    assert authority.infer_level(ref_document=doc, source_type="public") == authority.REFERENCE_LEVEL


def test_law_ref_code_may_be_empty(lib):
    (author, *_), _law = lib
    tag = uuid.uuid4().hex[:4]
    with SessionLocal() as db:
        law = _src(db, author, f"中华人民共和国示范补号{tag}法")
        assert "ref_code" not in _failed(law)                               # 法律：有版本标识，文号可空
        law.ref_version = ""
        db.commit()
        assert "ref_code" in prereview.src_run(db, law, rerun=True)         # 没有版本标识仍要文号
        rule = _src(db, author, f"示范补号{tag}规定")
        assert "ref_code" in _failed(rule)                                  # 非法律照旧


def test_clean_title_and_agency():
    assert ref_backfill.agency_name("中国民用航空局") and ref_backfill.agency_name("")
    assert not ref_backfill.agency_name("中华人民共和国网络安全法")
    assert ref_backfill.clean_title("中华人民共和国电信条例_中央网络安全和信息化委员会办公室") == "中华人民共和国电信条例"
    assert ref_backfill.clean_title("中国保险行业协会 法律 中华人民共和国保险法") == "中华人民共和国保险法"
    assert ref_backfill.clean_title("中华人民共和国民用航空法（2026年7月1日起施行）") == "中华人民共和国民用航空法"


def test_cli_dry_run_then_apply(lib, model, tmp_path, monkeypatch, capsys):
    (author, _expert, admin), _law = lib
    monkeypatch.setattr(cli.kb, "SessionLocal", SessionLocal)
    monkeypatch.setattr(get_settings(), "kb_src_auto_publish", True)
    monkeypatch.setattr(get_settings(), "kb_candidate_shadow", False)
    tag = uuid.uuid4().hex[:4]
    with SessionLocal() as db:
        fix = _src(db, author, f"示范补号{tag}条例")
        fix.ref_document = "示范民用航空局"                                 # 依据文件名记成了机关名
        db.commit()
        off = _src(db, author, f"示范党内{tag}工作条例")
        draft = _src(db, author, f"示范{tag}规定（征求意见稿）")
        assert "ref_code" in _failed(fix)
        ids = {k: v.item.doc_id for k, v in (("fix", fix), ("off", off), ("draft", draft))}
        fid = fix.id
    plan = tmp_path / "plan.csv"
    plan.write_text("doc_id,import_key,source_key,category,disposition,ref_code,actual_title,version_label\n"
                    f"{ids['fix']},k,s,明示,补号（保留）,国务院令第999号,示范补号{tag}条例_中国政府网,\n"
                    f"{ids['off']},k,s,党内法规,下线,,,\n"
                    f"{ids['draft']},k,s,征求意见稿,保留·参考,,,\n"
                    "KB-999999,k,s,明示,补号（保留）,令第1号,不存在,\n", encoding="utf-8-sig")
    ns = argparse.Namespace(plan=str(plan), as_user=admin.username, dry_run=True)

    assert cli.kb_ref_backfill(ns) == 0
    out = capsys.readouterr().out
    assert "未写库" in out and "补文号 1" in out and "更正依据文件名 1" in out and "下线 1" in out
    assert "标参考" in out and "库里找不到 1" in out
    with SessionLocal() as db:
        v = db.get(KbVersion, fid)
        assert v.ref_code == "" and v.status == "in_review"
        assert not db.scalar(select(KbItem).where(KbItem.doc_id == ids["off"])).retired

    ns.dry_run = False
    assert cli.kb_ref_backfill(ns) == 0
    out = capsys.readouterr().out
    assert "初审通过自动发布 1" in out and "下线 1" in out
    with SessionLocal() as db:
        v = db.get(KbVersion, fid)
        assert (v.ref_code, v.ref_document, v.status) == ("国务院令第999号", f"示范补号{tag}条例", "published")
        assert v.auto_review == "platform" and _failed(v) == []
        assert db.scalar(select(KbItem).where(KbItem.doc_id == ids["off"])).retired
        assert db.scalar(select(KbVersion).join(KbVersion.item).where(KbItem.doc_id == ids["draft"])).status == "in_review"
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.ref_backfill").order_by(AuditLog.id.desc()))
        assert "国务院令" not in log.detail and "示范" not in log.detail          # 审计不记文号、标题

    assert cli.kb_ref_backfill(ns) == 0                                     # 可复跑
    out = capsys.readouterr().out
    assert "不在审" in out and "已下线 1" in out and "初审通过自动发布" not in out


def test_retire_needs_admin(lib, tmp_path):
    (author, expert, _admin), _law = lib
    with SessionLocal() as db:
        v = _src(db, author, f"示范{uuid.uuid4().hex[:4]}内部办法")
        rows = [ref_backfill.Row(doc_id=v.item.doc_id, disposition="下线")]
        rep = ref_backfill.run(db, db.merge(expert), rows, apply=True)
        assert rep.counts["retire_denied"] == 1 and not v.item.retired
