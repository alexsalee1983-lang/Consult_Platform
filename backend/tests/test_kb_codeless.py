"""六期 B87（12-12 决定、12-24 C1）：无文号公开资料（指南、白皮书、研究报告、无号通知、征求意见稿）归类放行。

Agent 明确答 has_code=false、程序复核原文开头确实没有文号，且发布机关、日期（原文能定位）、白名单网址俱全才豁免，
入库标“参考”（ref_status=reference），不作现行依据；国标、行标、地标不豁免；任一必要条件缺失照旧转人工。
"""
import dataclasses
import hashlib
import json
import uuid
from datetime import date

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.kb import autopublish, prereview, source_fill, sources
from app.models import AuditLog, Job, KbReview, KbVersion, User
from app.services import gateway

from .conftest import create_user

BODY = ("示范机关\n2023年5月10日\n第一条 为了指导示范数据安全工作，制定本{kind}。\n"
        "第二条 运营者宜建立数据分类分级制度。\n第三条 本{kind}由示范机关负责解释。\n")
URL = "https://www.example.gov.cn/guide/1"
KINDS = ("指南", "白皮书", "研究报告", "通知", "征求意见稿")
REPLY = {"code": "", "has_code": False, "publisher": "示范机关", "effective": "", "published": "2023-05-10",
         "status": "current", "readable": True, "sure": True, "note": "原文未载文号"}
TWO_FAMILIES = json.dumps({"models": [{"id": "ds-s", "family": "deepseek", "tier": "standard"},
                                      {"id": "glm-s", "family": "glm", "tier": "standard"}]})


def _doc(kind: str = "指南", **kw) -> tuple[sources.Doc, str]:
    title = kw.pop("title", f"示范数据安全{kind}")
    text = kw.pop("text", BODY.format(kind=kind))
    d = sources.Doc(file="a.txt", title=title, publisher="示范机关", published="2023-05-10", url=URL,
                    code_exempt=True)
    return dataclasses.replace(d, **kw), text


@pytest.mark.parametrize("kind", KINDS)
def test_each_kind_codeless_ok(kind):
    d, text = _doc(kind)
    assert sources.codeless_ok(d, text)


@pytest.mark.parametrize("change", [
    {"code_exempt": False},                       # Agent 没明确答原文没有文号
    {"publisher": ""},                            # 发布机关空
    {"published": "", "effective": None},         # 日期空
    {"published": "2022-01-01"},                  # 日期原文里定位不到
    {"url": "https://www.example.com/guide"},     # 网址不在白名单
    {"title": "示范数据安全管理办法"},             # 不是可豁免类别
    {"title": "中华人民共和国示范法"},             # 法律沿用通过日期口径
    {"title": "信息安全技术 示范数据安全指南"},    # 国标式命名
    {"mode": "catalog"},                          # 标准按目录切
])
def test_missing_condition_not_ok(change):
    d, text = _doc()
    assert not sources.codeless_ok(dataclasses.replace(d, **change), text)


@pytest.mark.parametrize("text", [
    BODY.format(kind="指南").replace("2023年5月10日", "示发〔2023〕5号\n2023年5月10日"),     # 原文其实有文号
    "GB/T 99999-2023\n" + BODY.format(kind="指南"),                                         # 标准号
    "中华人民共和国国家标准\n" + BODY.format(kind="指南"),                                   # 国标封面
    "JR/T 0999-2023\n金融行业标准\n" + BODY.format(kind="指南"),                            # 行标
    "DB11/T 999-2023\n" + BODY.format(kind="指南"),                                         # 地标
])
def test_text_with_code_or_standard_not_ok(text):
    d, _ = _doc()
    assert not sources.codeless_ok(d, text)


def test_effective_date_alone_is_enough():
    d, text = _doc(published="", effective=date(2023, 5, 10))
    assert sources.codeless_ok(d, text)


def test_verify_passes_code_only_when_codeless_ok():
    d, text = _doc()
    data = text.encode()
    d = dataclasses.replace(d, sha256=hashlib.sha256(data).hexdigest())
    entries, rejected, _ = sources.split_doc(d, data)
    assert entries and all(e.content.ref_status == "reference" for e in entries)    # 入库标参考
    assert "code" not in sources.verify(d, data, entries, rejected)
    d2 = dataclasses.replace(d, code_exempt=False)
    e2, r2, _ = sources.split_doc(d2, data)
    assert "code" in sources.verify(d2, data, e2, r2) and e2[0].content.ref_status == "current"


@pytest.mark.parametrize("reply,ok", [
    (REPLY, True),
    ({**REPLY, "has_code": None}, False),          # 没明确回答：不得“抽不到就放行”
    ({**REPLY, "has_code": True}, False),
    ({**REPLY, "publisher": "别的机关"}, False),    # 发布机关原文里没有（清单也空）
    ({**REPLY, "published": "2022-01-01"}, False),  # 日期原文里没有
])
def test_check_exempts_only_on_explicit_has_code_false(reply, ok):
    d, text = _doc(publisher="", published="", code_exempt=False)
    out, filled, stuck = source_fill.check(d, ["code"], reply, text)
    assert ("code" not in stuck) is ok
    assert out.code_exempt is ok and (filled.get("code_exempt") == "true") is ok


def test_ref_code_ok_reference_status():
    v = KbVersion(ref_code="", ref_document="示范数据安全指南", ref_status="reference", ref_version="2023")
    assert prereview.ref_code_ok(v)
    assert not prereview.ref_code_ok(KbVersion(ref_code="", ref_document="示范数据安全指南", ref_status="current"))
    assert not prereview.ref_code_ok(KbVersion(ref_code="", ref_document="信息安全技术 示范指南",
                                               ref_status="reference"))


# ---- 端到端：入库流水线交 Agent，程序复核过即自动发布、标参考 ----

HEAD = "文件名,名称,文号/标准号,发布机关,现行状态,原网址,获取方式,sha256\n"


class _Model:
    def __init__(self, reply: dict):
        self.reply = json.dumps(reply, ensure_ascii=False)

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "glm-s"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": self.reply}}], "usage": {}})


@pytest.fixture
def _env(monkeypatch):
    s = get_settings()
    for k, v in {"kb_sample_fail_max": 1.0, "kb_sample_rate_agent": 1.0, "kb_agent_auto_publish": True,
                 "kb_sample_confidence": 0.3, "llm_base_url": "http://model.internal/v1",
                 "llm_model_catalog": TWO_FAMILIES}.items():
        monkeypatch.setattr(s, k, v)
    yield
    gateway.set_transport(None)


def _batch(tmp_path, title: str, kind: str = "指南"):
    data = BODY.format(kind=kind).replace("第一条 ", f"第一条 （{title}）", 1).encode()
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    (src / "a.txt").write_bytes(data)
    manifest = tmp_path / "list.csv"
    manifest.write_text(HEAD + f"a.txt,{title},,示范机关,现行,{URL},已下载,{hashlib.sha256(data).hexdigest()}\n",
                        encoding="utf-8")
    return manifest, src


def _run(tmp_path, title: str, reply: dict) -> list[KbVersion]:
    gateway.set_transport(httpx.MockTransport(_Model(reply).handler))
    manifest, src = _batch(tmp_path, title)
    with SessionLocal() as db:
        op = db.scalar(select(User).where(User.username == create_user(("knowledge_expert",))[0]))
        assert autopublish.run(db, op, manifest, src).docs[0].failed == ["code"]
        job = db.scalar(select(Job).where(Job.kind == source_fill.JOB).order_by(Job.id.desc()))
        source_fill.run(db, json.loads(job.payload))
        vs = list(db.scalars(select(KbVersion).where(KbVersion.ref_document == title)))
        for v in vs:
            db.expunge(v)
        log = db.scalar(select(AuditLog).where(AuditLog.action == "kb.source_fill").order_by(AuditLog.id.desc()))
        assert "制定本" not in str(log.detail) and title not in str(log.detail)       # 审计只记类别
        return vs


def test_codeless_guide_published_as_reference(tmp_path, _env):
    title = f"示范数据安全指南{uuid.uuid4().hex[:6]}"
    vs = _run(tmp_path, title, REPLY)
    assert vs and {(v.status, v.ref_status, v.ref_code) for v in vs} == {("published", "reference", "")}
    with SessionLocal() as db:
        r = db.scalar(select(KbReview).where(KbReview.version_id == vs[0].id, KbReview.review_role == source_fill.ROLE))
        assert r.findings["source_fill"]["code_check"] == "codeless"
        assert r.findings["source_fill"]["has_code"] is False        # #2270：记 Agent 答的真假，取分布用


def test_codeless_without_explicit_answer_goes_manual(tmp_path, _env):
    title = f"示范数据安全指南{uuid.uuid4().hex[:6]}"
    vs = _run(tmp_path, title, {k: v for k, v in REPLY.items() if k != "has_code"})
    assert vs and {(v.status, v.ref_status) for v in vs} == {("in_review", "current")}
    with SessionLocal() as db:
        r = db.scalar(select(KbReview).where(KbReview.version_id == vs[0].id, KbReview.review_role == source_fill.ROLE))
        assert "has_code" not in r.findings["source_fill"]


def test_retry_code_reruns_new_style_code_flag_once(tmp_path, _env):
    """B87 补扫：B87 之前的新式文号卡点（有 code_check、没 code_rule）retry_code 可重排一次并就地更新记录。"""
    title = f"示范数据安全指南{uuid.uuid4().hex[:6]}"
    vs = _run(tmp_path, title, {k: v for k, v in REPLY.items() if k != "has_code"})
    manifest, src = tmp_path / "list.csv", tmp_path / "src"
    with SessionLocal() as db:
        for r in db.scalars(select(KbReview).where(KbReview.review_role == source_fill.ROLE,
                                                   KbReview.version_id.in_([v.id for v in vs]))):
            f = dict(r.findings["source_fill"])
            f.pop("code_rule", None)
            r.findings = {"source_fill": f}
        for j in db.scalars(select(Job).where(Job.kind == source_fill.JOB, Job.status == "queued")):
            j.status = "done"                   # 上一轮已在本用例里同步跑过
        db.commit()
        assert not source_fill.src_backlog(db, manifest, src).queue
        gateway.set_transport(httpx.MockTransport(_Model(REPLY).handler))
        source_fill.src_backfill(db, manifest, src, operator="cli", retry_code=True)
        job = db.scalar(select(Job).where(Job.kind == source_fill.JOB).order_by(Job.id.desc()))
        assert source_fill.run(db, json.loads(job.payload))["published"] == len(vs)
        assert {(v.status, v.ref_status) for v in db.scalars(select(KbVersion).where(
            KbVersion.ref_document == title))} == {("published", "reference")}
        assert not source_fill.src_backlog(db, manifest, src, retry_code=True).queue          # 仅一次


# ---- #2131：印发、转发法律法规或标准的通知不算“无号通知”（按书名号内文件和转发用语判断，不按标题子串） ----

@pytest.mark.parametrize("title", [
    "关于印发《示范数据安全管理办法》的通知",
    "关于转发《中华人民共和国示范法》的通知",
    "关于印发《示范数据安全管理规定》的通知",
    "关于转发《信息安全技术 示范数据安全指南》的通知",     # 书名号内是国标式命名
    "关于发布示范数据安全国家标准的通知",
    "关于印发示范数据安全管理办法的通知",                   # 没有书名号的印发转发
    "关于转发示范条例实施细则的通知",
])
def test_forwarding_notice_not_codeless(title):
    assert sources.codeless_kind(title) == ""
    d, text = _doc("通知", title=title)
    assert not sources.codeless_ok(d, text)


@pytest.mark.parametrize("title,kind", [
    ("关于开展示范数据安全检查工作的通知", "通知"),
    ("关于印发《示范数据安全指南》的通知", "指南"),          # 书名号内本身是可豁免类别
    ("关于征求《示范数据安全管理办法（征求意见稿）》意见的通知", "征求意见稿"),
    ("关于发布2023年度示范项目名单的通知", "通知"),
])
def test_plain_notice_still_codeless(title, kind):
    assert sources.codeless_kind(title) == kind
    d, text = _doc("通知", title=title)
    assert sources.codeless_ok(d, text)
