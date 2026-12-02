"""五期 A63：顾问对话不选 Agent，由平台按当前页上下文路由（docs/交付链人机分工与页面.md 第八节 2）。

只在交付侧 Agent 里选（知识侧 Agent 不能读项目区，硬规则不变）；对不上或目标 Agent 未就绪时用咨询协调。
同一项目同一会话：路由只在新建对话时做一次，之后切页沿用。
"""
from __future__ import annotations

import re

from sqlalchemy.orm import Session

from . import roster, runtime

DEFAULT = "consult-coordinator"
# 交付件代号 → 主责 Agent（D1 启动、D2/D3 调研、D4 差距、D5/D6 方案与制度、D7 路线图、D8 汇报）
BY_DELIVERABLE = {"D1": DEFAULT, "D2": "research-interview", "D3": "research-interview",
                  "D4": "compliance-basis", "D5": "solution-policy-designer", "D6": "solution-policy-designer",
                  "D7": "solution-policy-designer", "D8": "report-writer"}
DELIVERY_SIDE = {c for c, _, side in roster.NINE if side == roster.DELIVERY}
_DCODE = re.compile(r"\b(D[1-9])\b")


def pick(db: Session, page: str | None) -> str:
    m = _DCODE.search(page or "")
    target = roster.resolve(db, BY_DELIVERABLE.get(m.group(1), DEFAULT) if m else DEFAULT)
    if target not in DELIVERY_SIDE:
        target = roster.resolve(db, DEFAULT)
    try:
        runtime.ready_doc(db, target)
        return target
    except runtime.AgentNotReady:
        return roster.resolve(db, DEFAULT)
