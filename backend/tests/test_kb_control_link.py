"""六期 #744：条目按引到的条款自动挂控制项（确定性一步）。"""
from __future__ import annotations

import secrets

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import control_link, importer
from app.kb.files import parse_entry
from app.models import KbItem, KbItemLabel, User

from .conftest import create_user
from .test_kb_import_eval import _entry


def test_standard_clause_maps_to_control():
    assert control_link.suggest("岗位", "依据 GB/T 22239-2019 8.1.7.1 设置安全管理岗位。", product="SOC") == [
        "SOC.ORG.01"]


def test_law_article_maps_and_filters_by_product():
    got = control_link.suggest("", "《中华人民共和国网络安全法》第二十三条要求……", product="SOC")
    assert {"SOC.ORG.05", "SOC.TEC.01"} <= set(got) and all(c.startswith("SOC.") for c in got)
    assert control_link.suggest("", "《中华人民共和国网络安全法》第二十三条要求……", product="IRE") == [
        c for c in control_link.suggest("", "《中华人民共和国网络安全法》第二十三条要求……", product="GEN")
        if c.startswith("IRE.")]


def test_own_document_heading_clause():
    body = "## 8.1.7.1 岗位设置\n\n应成立安全管理工作的职能部门。"
    assert control_link.suggest("", body, ref_code="GB/T 22239-2019", product="SOC") == ["SOC.ORG.01"]


def test_no_clause_no_link():
    assert control_link.suggest("等级保护概述", "参照 GB/T 22239-2019 开展差距分析。", product="SOC") == []
    assert control_link.suggest("", "《某不存在的办法》第三条", product="GEN") == []


def test_backfill_links_empty_only_and_is_idempotent():
    name, *_ = create_user(("knowledge_expert",))
    k1, k2 = f"cl-{secrets.token_hex(3)}", f"cl-{secrets.token_hex(3)}"
    body = "## 做法\n\n依据 GB/T 22239-2019 8.1.7.1 设置安全管理岗位。"
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        importer.import_entry(db, u, parse_entry(_entry(key=k1, body=body)))
        importer.import_entry(db, u, parse_entry(_entry(key=k2, body=body, control_ids="[SOC-MON-01]")))
        for k in (k1, k2):
            item = db.scalar(select(KbItem).where(KbItem.import_key == k))
            item.versions[-1].status = "published"
            item.current_version_id = item.versions[-1].id
        db.commit()
        r = control_link.backfill(db)
        assert r["linked"] >= 1
        a = db.scalar(select(KbItem).where(KbItem.import_key == k1))
        b = db.scalar(select(KbItem).where(KbItem.import_key == k2))
        assert a.control_ids == ["SOC.ORG.01"] and b.control_ids == ["SOC-MON-01"]
        assert db.scalar(select(KbItemLabel.value).where(KbItemLabel.item_id == a.id,
                                                         KbItemLabel.kind == "control")) == "SOC.ORG.01"
        again = control_link.backfill(db)
        assert again["linked"] == 0


def test_import_files_loads_catalog_idempotently():
    """#744 第二步：控制项目录随部署自动导入（knowledge/controls/v0.yaml + mappings_v0.yaml），重复导入不新增。"""
    from app.kb import controls
    from app.models import KbControl

    with SessionLocal() as db:
        controls.import_files(db)
        assert db.scalar(select(KbControl.id).where(KbControl.code == "SOC.ORG.01")) is not None
        again = controls.import_files(db)
        assert again == {"controls": 0, "checkpoints": 0, "mappings": 0, "frameworks": 0}
