"""五期 A63：公司知识问答（顾问对话全屏左栏“不在项目里”；docs/交付链人机分工与页面.md 第八节 7、第九节 1）。

只用公司知识库（已发布、按可见范围），不带任何项目资料；问答不存库（页面自己留本次的问答），
答案附“依据原文卡”（条目编号、版本、出处），原文卡上可标“有用 / 过时 / 不对”。
提问先过机密级检测（命中即拦截、不检索、不发模型）；模型调用只经网关；审计只记长度和条目数，不记原文。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..core import audit
from ..models import User
from ..services import gateway, guard
from . import search as kb_search

MAX_ITEMS = 6
SNIPPET = 300
SYSTEM = ("你是公司安全咨询团队的知识助手，只依据下面给出的公司知识库条目回答顾问的问题，不编造条目里没有的内容；"
          "回答里用 [条目编号] 标出依据；知识库里没有的，直接说“知识库里还没有这方面的条目”。"
          "不出具或暗示等保测评结论、密评结论、认证结论，只给差距分析、符合性初判、整改建议。")


class AskError(Exception):
    def __init__(self, status: int, detail: object) -> None:
        super().__init__(str(detail))
        self.status, self.detail = status, detail


def ask(db: Session, user: User, question: str, history: list[dict] | None = None) -> dict:
    question = (question or "").strip()
    if not question:
        raise AskError(422, "问题不能为空")
    hist = [{"role": "user" if h.get("role") == "user" else "assistant", "content": str(h.get("content", ""))[:4000]}
            for h in (history or [])][-12:]
    g = guard.check("\n".join([question, *(h["content"] for h in hist if h["role"] == "user")]))
    if g.blocked:
        audit.record(db, actor=user.username, action="kb.ask", result="blocked", length=len(question),
                     categories=sorted({f.kind for f in g.findings}))
        raise AskError(422, {"blocked": True, "summary": g.summary() + "，没有检索，也没有发给大模型",
                             "findings": [{"kind": f.kind, "label": f.label, "excerpt": f.excerpt} for f in g.findings[:10]]})
    try:
        hits = kb_search.search(db, user, question, limit=MAX_ITEMS, purpose="kb.ask")["items"]
    except kb_search.SearchError as e:
        raise AskError(e.status, e.detail) from e
    lines = ["# 公司知识库检索结果"]
    for h in hits:
        lines.append(f"- [{h['doc_id']}] {h['title']}" + (f" / {h['heading']}" if h.get("heading") else "")
                     + (f"（引用格式：{h['citation']}）" if h.get("citation") else "")
                     + f"\n  摘录：{h['snippet'][:SNIPPET]}")
    if not hits:
        lines.append("（本次没有检索到相关条目）")
    try:
        out = gateway.complete(question, tier="standard", project_code="", system=SYSTEM + "\n\n" + "\n".join(lines),
                               history=hist or None)
    except gateway.ExternalModelForbidden as e:
        raise AskError(403, str(e)) from e
    except gateway.BlockedError as e:
        raise AskError(422, {"blocked": True, "summary": str(e)}) from e
    except gateway.GatewayError as e:
        raise AskError(502, "模型暂时不可用，请稍后再试") from e
    refs = [{"doc_id": h["doc_id"], "version": h["version"], "title": h["title"], "heading": h.get("heading", ""),
             "layer": h["layer"], "citation": h.get("citation", ""), "review_date": h.get("review_date")} for h in hits]
    audit.record(db, actor=user.username, action="kb.ask", result="allowed", length=len(question),
                 refs=len(refs), model=out.model)
    return {"answer": out.text, "model": out.model, "demo": out.demo, "references": refs}
