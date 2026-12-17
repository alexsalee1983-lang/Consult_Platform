"""六期 A219（#1512）：投料箱误投模板识别——公司模板格式转新版候选、不进知识条目；客户提供的模板拒收并审计（不记原文）。"""
import json

from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog, KbUpload
from app.project import doc_templates

from .conftest import create_user, logged_in_client
from .kb_samples import docx_bytes
from .test_doc_templates import _tpl, mem  # noqa: F401  公司模板夹具与样例


def _c(roles=("consultant",)):
    return logged_in_client(app, create_user(roles))


def _km():
    return _c(("knowledge_admin",))


def _drop(c, name: str, data: bytes, client: str = ""):
    return c.post("/api/kb/intake", data={"client": client} if client else {},
                  files={"file": (name, data, "application/octet-stream")})


def _last_intake_audit() -> AuditLog:
    with SessionLocal() as db:
        return db.scalars(select(AuditLog).where(AuditLog.action == "kb.intake").order_by(AuditLog.id.desc())).first()


def _no_upload(data: bytes) -> bool:
    import hashlib

    with SessionLocal() as db:
        return db.scalar(select(KbUpload).where(KbUpload.sha256 == hashlib.sha256(data).hexdigest())) is None


def test_company_template_routed_to_candidate_not_knowledge(mem):  # noqa: F811
    data = _tpl(cover="投料误投的公司报告母版")
    r = _drop(_km(), "报告母版.docx", data)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["routed"] == "template_candidate" and body["template_candidate"] > 0
    assert "已转模板候选" in body["message"]
    cands = doc_templates.list_candidates()
    assert [x["id"] for x in cands] == [body["template_candidate"]]
    assert cands[0]["origin"] == "upload" and cands[0]["stage"] == "candidate"
    assert "来源未声明" in cands[0]["note"]                    # 统筹初审：未声明来源，审核时确认
    assert _no_upload(data)                                   # 不进知识投料、不起草知识条目
    a = _last_intake_audit()
    d = json.loads(a.detail)
    assert a.result == "routed" and d["reason"] == "template" and d["template_candidate"] == body["template_candidate"]
    assert "母版" not in a.detail and "投料误投" not in a.detail      # 不记文件名与原文


def test_client_template_rejected_and_audited(mem):  # noqa: F811
    c = _c()
    data = _tpl(cover="客户提供的报告模板")
    r = _drop(c, "客户报告模板.docx", data, client="MFG-C")
    assert r.status_code == 422 and "已拒收" in r.json()["detail"] and "客户" in r.json()["detail"]
    a = _last_intake_audit()
    d = json.loads(a.detail)
    assert a.result == "blocked" and d["reason"] == "client_template" and a.project_code == "外:MFG-C"
    assert "模板" not in a.detail.replace("client_template", "")      # 不记文件名与原文
    assert doc_templates.list_candidates() == [] and _no_upload(data)
    # 没有锁定区标记、只是文件名像模板，客户来源同样拒收
    plain = docx_bytes([("Heading 1", "客户版式"), ("Normal", "封面与目录")])
    r = _drop(c, "MFG-C 报告母版.docx", plain, client="MFG-C")
    assert r.status_code == 422 and "已拒收" in r.json()["detail"] and _no_upload(plain)


def test_incomplete_company_template_rejected_with_hint(mem):  # noqa: F811
    data = _tpl(skip="{{密级}}", cover="缺密级位的母版")
    r = _drop(_km(), "母版.docx", data)
    assert r.status_code == 422 and "缺少程序锁定区" in r.json()["detail"]
    assert doc_templates.list_candidates() == [] and _no_upload(data)


def test_name_only_without_lock_marks_stays_knowledge(mem):  # noqa: F811
    data = docx_bytes([("Heading 1", "值班交接写法模板"), ("Normal", "交接时逐项核对告警队列。")])
    r = _drop(_c(), "值班交接模板.docx", data)
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "received" and doc_templates.list_candidates() == []


def test_non_admin_template_rejected_not_registered(mem):  # noqa: F811
    """统筹初审 #1575：登记模板候选只给知识管理员（同 POST /api/settings/templates/candidates），其他角色投模板 422。"""
    for roles in (("consultant",), ("knowledge_expert",), ("project_lead",)):
        data = _tpl(cover=f"非管理员误投的母版 {roles[0]}")
        r = _drop(_c(roles), "报告母版.docx", data)
        assert r.status_code == 422 and "知识管理员" in r.json()["detail"], roles
        assert doc_templates.list_candidates() == [] and _no_upload(data)
        a = _last_intake_audit()
        assert a.result == "blocked" and json.loads(a.detail)["reason"] == "template_not_admin"
        assert "母版" not in a.detail


def test_client_writing_material_named_template_stays_knowledge(mem):  # noqa: F811
    """统筹初审 #1575 反例：客户来源、文件名带“模板”的写法资料（无锁定区标记）不算文档模板，照常进知识投料。"""
    data = docx_bytes([("Heading 1", "MFG-C 值班交接写法模板"), ("Normal", "交接时逐项核对告警队列与工单。")])
    r = _drop(_c(), "值班交接写法模板.docx", data, client="MFG-C")
    assert r.status_code == 201, r.text
    assert r.json()["status"] == "received" and doc_templates.list_candidates() == []
