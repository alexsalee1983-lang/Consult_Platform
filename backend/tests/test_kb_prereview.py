"""五期 A94：批量草稿初审（只用虚拟数据、模拟模型）。

TPL / POL 公开资料交知识审核 Agent 只出初审意见（PIT #1848 起按第二级）；依据原文 SRC 按程序规则初审；未见问题的可成批认可，
拿不准的标出理由留人；开关 KB_PREREVIEW_AUTO_PUBLISH 打开才按第二级自动发布。
"""
import argparse
import json
import uuid

from sqlalchemy import select

from app import cli
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import agent_review, compliance_auto, expert_ux, importer, prereview, sources
from app.kb import review as rv
from app.models import AuditLog, Job, KbVersion

from . import test_kb_agent_review as ar
from .test_kb_agent_review import PASS, _submitted

lib, model = ar.lib, ar.model
TPL_BODY = "## 适用范围\n\n本模板用于{客户名称}的安全运营服务方案，章节按服务产品 SOC 的交付件结构给出。"
OFFICIAL = "公开资料：https://law.example.gov.cn/a89/1"


def _tpl(db, author, law, **extra) -> KbVersion:
    return _submitted(db, db.merge(author), law, TPL_BODY, doc_type="TPL", title="安全运营方案模板",
                      summary="SOC 方案模板", **extra)


def _jobs(db, vid: int) -> int:
    return sum(1 for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review"))
               if json.loads(j.payload).get("version_id") == vid)


def test_tpl_prereview_advises_only(lib, model, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_prereview_auto_publish", False)   # #1275 起默认开；本测试看“只出意见”档
    (author, expert, _), law = lib
    model(PASS)
    with SessionLocal() as db:
        v = _tpl(db, author, law, source_detail=OFFICIAL)
        assert agent_review.prereview(v) and not agent_review.eligible(v)
        assert _jobs(db, v.id) == 1                                         # 提交即排 Agent 初审（后台）
        assert agent_review.run(db, v).status == "manual"
        assert v.status == "in_review" and v.auto_review in (None, "") and v.sample_state in (None, "", "none")
        r = next(x for x in v.reviews if x.review_role == "agent")
        assert r.decision == "approve" and r.findings["level"] == "prereview" and "初审" in r.comment
        assert not expert_ux._flags([], expert_ux._agent(v))                 # 未见问题：专家工作台可成批认可
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.agent_review").order_by(AuditLog.id.desc()))
        assert json.loads(log.detail)["level"] == "prereview" and "客户名称" not in log.detail
        rv.review(db, db.merge(expert), v, "content", "approve")             # 拍板仍由人
        assert any(x.review_role == "content" for x in v.reviews)


def test_tpl_prereview_flag_marks_reason(lib, model, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_prereview_auto_publish", False)   # #1275 起默认开；本测试看“只出意见”档
    (author, *_), law = lib
    model({**PASS, "checks": {**PASS["checks"], "confidential": {"pass": False, "reason": "存疑：残留系统名"}},
           "issues": [{"severity": "阻断", "check": "confidential", "location": "适用范围", "problem": "残留系统名",
                       "suggestion": "换成占位符"}], "conclusion": "存疑"})
    with SessionLocal() as db:
        v = _tpl(db, author, law)
        agent_review.run(db, v)
        r = next(x for x in v.reviews if x.review_role == "agent")
        assert r.decision == "flag" and v.status == "in_review"
        assert expert_ux._flags([], expert_ux._agent(v))                     # 成批认可会跳过，留人逐条看


def test_switch_on_tpl_autopublishes(lib, model, monkeypatch):
    (author, *_), law = lib
    model(PASS)
    monkeypatch.setattr(get_settings(), "kb_prereview_auto_publish", True)
    monkeypatch.setattr(get_settings(), "kb_candidate_shadow", False)
    with SessionLocal() as db:
        v = _tpl(db, author, law, source_detail=OFFICIAL)
        assert agent_review.eligible(v) and not agent_review.prereview(v)
        assert agent_review.run(db, v).status == "published" and v.auto_review == "agent"
        v.item.retired = True                                               # 不留给其他用例的检索
        db.commit()


def _src(db, author, url: str = "", code: str = "主席令第9号") -> KbVersion:
    d = sources.Doc(file="s.txt", title=f"示范初审法{uuid.uuid4().hex[:6]}", code=code, version="2030", url=url)
    e = sources.split_doc(d, "第一条 为了示范初审，制定本法。\n第二条 运营者应当建立台账。\n".encode())[0][1]
    r = importer.import_entry(db, db.merge(author), e, submit=True)
    return db.get(KbVersion, r.version_id)


def test_src_rules_prereview_on_submit(lib, monkeypatch):
    monkeypatch.setattr(get_settings(), "kb_src_agent_review", False)       # #2506 起默认交 Agent；本测试看平台初审档
    (author, *_), _law = lib
    with SessionLocal() as db:
        ok = _src(db, author, url="https://law.example.gov.cn/a89/src")
        r = next(x for x in ok.reviews if x.review_role == "agent")
        assert (r.reviewer, r.decision, ok.status) == (prereview.REVIEWER, "approve", "in_review")
        bad = _src(db, author, code="")                                      # 没有文号、来源没有网址
        r = next(x for x in bad.reviews if x.review_role == "agent")
        assert r.decision == "flag" and set(r.findings["rules_failed"]) >= {"ref_code", "source"}
        assert "没有文号或标准号" in r.comment and expert_ux._flags([], expert_ux._agent(bad))
        assert prereview.src_run(db, bad) is None                            # 幂等
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.prereview").order_by(AuditLog.id.desc()))
        assert "运营者" not in log.detail


def test_backfill_prereviews_backlog(lib, model, monkeypatch, capsys):
    (author, *_), law = lib
    monkeypatch.setattr(cli.kb, "SessionLocal", SessionLocal)
    monkeypatch.setattr(get_settings(), "kb_prereview_auto_publish", False)   # #1275 起默认开；本测试看“只出意见”档
    monkeypatch.setattr(get_settings(), "kb_src_agent_review", False)         # #2506 起默认交 Agent；本测试看平台初审档
    monkeypatch.setattr(get_settings(), "kb_compliance_auto", False)
    with SessionLocal() as db:
        src = _src(db, author, url="https://law.example.gov.cn/a89/bf")
        for r in [x for x in src.reviews if x.review_role == "agent"]:      # 模拟 A94 上线前提交的积压
            db.delete(r)
        tpl = _tpl(db, author, law)
        for j in db.scalars(select(Job).where(Job.kind == "kb.agent_review")):
            if json.loads(j.payload).get("version_id") == tpl.id:
                j.status = "done"
        db.commit()
        sid, tid = src.id, tpl.id
    monkeypatch.setattr(get_settings(), "kb_compliance_auto", True)

    assert cli.kb_review_backfill(argparse.Namespace(dry_run=True, limit=None)) == 0
    out = capsys.readouterr().out
    assert "按初审去向" in out and "待依据原文规则初审" in out and "待交知识审核 Agent 初审" in out
    with SessionLocal() as db:
        assert not any(r.review_role == "agent" for r in db.get(KbVersion, sid).reviews)

    assert cli.kb_review_backfill(argparse.Namespace(dry_run=False, limit=None)) == 0
    with SessionLocal() as db:
        assert any(r.reviewer == prereview.REVIEWER for r in db.get(KbVersion, sid).reviews)
        assert _jobs(db, tid) == 2                                           # 积压的 TPL 补排一次 Agent 初审


def test_public_bmk_autopublishes_without_expert(lib, model, monkeypatch):
    """#1240（负责人 12-11 #1228 Q4）：来源为公开资料的 BMK 不需要专家认可，开关关着也按第二级自动发布；
    非公开来源的基准数据仍是公司做法，须作者以外的知识专家认可。"""
    from app.kb import meta

    (author, *_), law = lib
    model(PASS)
    monkeypatch.setattr(get_settings(), "kb_prereview_auto_publish", False)
    monkeypatch.setattr(get_settings(), "kb_candidate_shadow", False)
    with SessionLocal() as db:
        v = _submitted(db, db.merge(author), law, "## 经验数值\n\n每 2 万 EPS 配 1 名分析员（公开行业报告）。",
                       doc_type="BMK", title="SOC 分析员配比", summary="公开基准数据", source_detail=OFFICIAL)
        assert agent_review.eligible(v) and not agent_review.prereview(v)
        assert prereview.bucket(v, auto_publish=True) == "agent_auto"
        assert agent_review.run(db, v).status == "published" and v.auto_review == "agent"
        assert not any(x.review_role == "content" for x in v.reviews)       # 无人工认可
        v.item.retired = True
        db.commit()
    assert meta.derive_kind("BMK", "public") == "" and meta.derive_kind("BMK", "expert") == "practice"
    assert "practice" in meta.EXPERT_ONLY_KINDS


def _std(db, author, license: str, mode: str) -> KbVersion:
    d = sources.Doc(file="g.txt", title=f"示范标准{uuid.uuid4().hex[:6]}", code="GB/T 99001-2030", version="2030",
                    mode=mode, license=license)
    e = sources.split_doc(d, "8.1.4.1 身份鉴别\n应对登录用户进行身份标识和鉴别。\n".encode())[0][0]
    r = importer.import_entry(db, db.merge(author), e, submit=True)
    return db.get(KbVersion, r.version_id)


def test_licensed_gb_fulltext_not_copyright_flag(lib):
    """#1287：按公司授权收录的国标全文（B44，带授权标记）不再报“国标只收条款目录”；未授权全文照报。"""
    (author, *_), _law = lib
    with SessionLocal() as db:
        lic = _std(db, author, "公司授权 L-2030-01", "section")
        assert sources.LICENSED_NOTE in lic.body
        assert "copyright" not in compliance_auto.rule_exceptions(db, lic)
        cat = _std(db, author, "", "catalog")
        assert "copyright" not in compliance_auto.rule_exceptions(db, cat)
        lic.body = lic.body.replace(sources.LICENSED_NOTE, "")                # 没有授权标记的全文
        assert "copyright" in compliance_auto.rule_exceptions(db, lic)
        db.rollback()
