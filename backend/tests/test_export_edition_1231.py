"""六期 #1231（A5 第四批）：统一导出框选“客户版 / 内部版”——后端导出加 edition 参数。

客户版（默认）与原导出一致；内部版页眉标“公司内部”，页脚与文件名标“内部版”，审计记 edition；
Word 与 PPT 都支持；非法取值 422。
"""
from __future__ import annotations

import io
import json
from urllib.parse import unquote

from docx import Document
from pptx import Presentation
from sqlalchemy import select

from app.core.db import SessionLocal
from app.main import app
from app.models import AuditLog

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project


def _setup():
    code = _new_project()
    user = create_user(("consultant",), {code: "member"})
    c = logged_in_client(app, user)
    c.put(f"{_base(code)}/outline", json={"titles": ["现状"]})
    c.put(f"{_base(code)}/sections/1", json={"body": "正文。"})
    return code, c


def _audits(code: str) -> list[dict]:
    with SessionLocal() as db:
        rows = db.scalars(select(AuditLog).where(AuditLog.action == "deliverable.export",
                                                 AuditLog.project_code == code).order_by(AuditLog.id))
        return [json.loads(a.detail) for a in rows]


def _hf(doc: Document) -> tuple[str, str]:
    s = doc.sections[0]
    return "\n".join(p.text for p in s.header.paragraphs), "\n".join(p.text for p in s.footer.paragraphs)


def test_word_client_default_and_internal():
    code, c = _setup()
    try:
        r = c.get(f"{_base(code)}/export")
        assert r.status_code == 200
        header, footer = _hf(Document(io.BytesIO(r.content)))
        assert "公司内部" not in header and "内部版" not in footer
        assert "内部版" not in unquote(r.headers["content-disposition"])

        r2 = c.get(f"{_base(code)}/export?edition=client")
        assert r2.status_code == 200 and "公司内部" not in _hf(Document(io.BytesIO(r2.content)))[0]

        r3 = c.get(f"{_base(code)}/export?edition=internal")
        assert r3.status_code == 200
        header, footer = _hf(Document(io.BytesIO(r3.content)))
        assert "公司内部 · 不对外" in header and footer.strip().startswith("内部版")
        assert "-内部版" in unquote(r3.headers["content-disposition"].split("filename*=UTF-8''")[1])

        assert [a.get("edition") for a in _audits(code)] == ["client", "client", "internal"]
        assert c.get(f"{_base(code)}/export?edition=draft").status_code == 422
    finally:
        c.__exit__(None, None, None)


def test_pptx_internal_edition():
    code, c = _setup()
    try:
        r = c.get(f"{_base(code)}/export?format=pptx&edition=internal")
        assert r.status_code == 200
        prs = Presentation(io.BytesIO(r.content))
        text = "\n".join(sh.text_frame.text for s in prs.slides for sh in s.shapes if sh.has_text_frame)
        assert "公司内部 · 不对外" in text
        assert "-内部版" in unquote(r.headers["content-disposition"].split("filename*=UTF-8''")[1])
        (a,) = _audits(code)
        assert a["edition"] == "internal" and a["format"] == "pptx"
    finally:
        c.__exit__(None, None, None)
