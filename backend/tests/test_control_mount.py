"""六期 B67：交付件章节挂控制项（起草时由引用条目带出）、按控制项反查章节、依据换版定位章节。"""
import secrets

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import basis_change
from app.kb import review as rv
from app.kb.items import ItemMeta, VersionContent
from app.main import app
from app.models import KbItem, Project, User
from app.project import kb_impact

from .conftest import create_user, logged_in_client
from .test_deliverables import _base, _new_project

def _updates(code: str) -> list[dict]:
    """#1196：项目级 knowledge-updates 接口已下线（交付件详情各章 knowledge_updates 已带），这里直接取服务结果。"""
    from app.models import Project
    from app.project import kb_impact
    with SessionLocal() as db:
        return kb_impact.project_updates(db, db.scalar(select(Project).where(Project.code == code)))


def _publish(db, users, layer: str, control: str, status: str = "current") -> str:
    expert, expert2, admin = users
    v = rv.new_item(db, expert, ItemMeta(layer=layer, domain="OPS", product="GEN", doc_type="REF", stage="通用",
                                         capabilities=["运营"], visible_roles=["consultant"], control_ids=[control]),
                    VersionContent(title=f"挂载测试 {layer} {secrets.token_hex(4)}", body="## 挂载样例 集中管控\n\n应集中分析。",
                                   source_type="public", source_detail="公开资料", ref_document="挂载测试标准",
                                   ref_version="2019", ref_status=status))
    rv.submit(db, expert, v)
    rv.review(db, expert2, v, "content", "approve")
    rv.review(db, admin, v, "compliance", "approve")
    db.refresh(v)
    return v.item.doc_id


def test_section_mounts_controls_reverse_lookup_and_basis_change_locates_section():
    names = [create_user(r)[0] for r in (("knowledge_expert",), ("knowledge_expert",), ("knowledge_admin",))]
    control = f"B67-{secrets.token_hex(3).upper()}"
    with SessionLocal() as db:
        users = [db.scalar(select(User).where(User.username == n)) for n in names]
        basis = _publish(db, users, "L4", control)          # 依据（章节不直接引用）
        practice = _publish(db, users, "L2", control)       # 章节引用的条目，与依据挂同一控制项

    code = _new_project()
    member = create_user(("consultant",), {code: "member"})
    with logged_in_client(app, member) as c, logged_in_client(app, create_user(("consultant",))) as other:
        c.put(f"{_base(code)}/outline", json={"titles": ["现状", "差距"]})
        assert c.put(f"{_base(code)}/sections/1", json={"body": f"日志应集中分析 [{practice}]。"}).status_code == 201
        c.put(f"{_base(code)}/sections/2", json={"body": "差距待定。[推断]"})

        # 1. 挂载：顾问没填，章节自动带出引用条目的控制项
        with SessionLocal() as db:                           # #1204：反查路由已下线，界面走 knowledge-updates 定位到章
            p = db.scalar(select(Project).where(Project.code == code))
            rows = kb_impact.control_sections(db, p, control)
            assert [(r["deliverable"], r["section"]) for r in rows] == [("D4", 1)]
            assert kb_impact.control_sections(db, p, "B67-NONE") == []
        assert c.get(f"/api/projects/{code}/control-refs/{control}").status_code == 404
        assert other.get(f"/api/projects/{code}/knowledge-updates").status_code == 404   # 2. 只给项目成员

        assert _updates(code) == []
        # 3. 依据换版（B26/B5 发布新状态）：挂同一控制项的在办章节进“需更新”
        with SessionLocal() as db:
            item = db.scalar(select(KbItem).where(KbItem.doc_id == basis))
            basis_change.publish_status(db, "platform", item, status="superseded", replaced_by="挂载测试标准-2030",
                                        effective=None, note="测试换版")
        rows = _updates(code)
        assert [(r["section"], r["doc_id"], r["change"], r["control_ids"]) for r in rows] == \
            [(1, basis, "basis", [control])]
        # 改写本章后提醒消失
        assert c.put(f"{_base(code)}/sections/1", json={"body": f"日志应集中分析并留存 [{practice}]。"}).status_code == 201
        assert _updates(code) == []
