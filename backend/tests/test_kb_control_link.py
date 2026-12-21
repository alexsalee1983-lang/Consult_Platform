"""六期 #744：条目按引到的条款自动挂控制项（确定性一步）。"""
from __future__ import annotations

import secrets

from sqlalchemy import select

from app.core.db import SessionLocal
from app.kb import control_link, importer, link_pool
from app.kb.items import CONTROL_IDS_MAX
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


NIRP = "国家网络安全事件应急预案"


def _nirp(head: str) -> list[str]:
    """kb-source-split 按章节切非国标文件（#855 应急预案）：正文首行“## 文号 章节号 标题”。"""
    return control_link.suggest(f"{NIRP} 中网办发文〔2017〕4号 {head}", f"## 中网办发文〔2017〕4号 {head}\n\n……",
                                ref_document=NIRP, ref_code="中网办发文〔2017〕4号", product="GEN")


def test_own_document_section_heading_non_standard():
    """#855：非国标文件按章节切的条目按自己的章节号挂，子节也挂到上级章节的映射；文号里的数字不当章节号。"""
    assert _nirp("4.2 应急响应") == ["IRE.RSP.05", "SOC.PRC.02"]
    assert _nirp("4.2.1 Ⅰ级响应") == ["IRE.RSP.05", "SOC.PRC.02"]
    assert _nirp("5 调查与评估") == ["IRE.GOV.01", "IRE.INC.01", "IRE.INC.03"]
    assert _nirp("2.3 各部门职责") == ["IRE.RSP.01"]
    assert _nirp("8.3 预案实施时间") == []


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


# ---- 第三步：引不到条款的条目经 Agent 按清单判断（#744） ----

from .test_kb_agent_review import model  # noqa: E402,F401  复用模拟模型夹具


def _published(body: str = "## 做法\n\n交接班时核对告警工单是否闭环，未闭环的移交下一班。"):
    name, *_ = create_user(("knowledge_expert",))
    key = f"cla-{secrets.token_hex(3)}"
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        importer.import_entry(db, u, parse_entry(_entry(key=key, body=body)))
        item = db.scalar(select(KbItem).where(KbItem.import_key == key))
        item.versions[-1].status = "published"
        item.current_version_id = item.versions[-1].id
        db.commit()
    return key


def _judge(key: str) -> tuple[str, KbItem]:
    with SessionLocal() as db:
        item = db.scalar(select(KbItem).where(KbItem.import_key == key))
        out = control_link.judge(db, item, item.versions[-1])
        db.refresh(item)
        return out, item


def test_agent_high_confidence_links_and_drops_unknown(model):  # noqa: F811
    soc = control_link.candidates("SOC")[0][0]
    m = model({"links": [{"id": soc, "confidence": "高"}, {"id": "XXX.NOPE.99", "confidence": "高"}], "reason": "讲交接班"})
    key = _published()
    out, item = _judge(key)
    assert out == "linked" and item.control_ids == [soc]
    assert any(soc in str(x) for x in m.requests[-1]["messages"])                 # 清单发给了模型
    with SessionLocal() as db:
        it = db.scalar(select(KbItem).where(KbItem.import_key == key))
        assert db.scalar(select(KbItemLabel.value).where(KbItemLabel.item_id == it.id,
                                                         KbItemLabel.kind == "control")) == soc
        assert key not in {i.import_key for i, _ in control_link.pending(db)}     # 已挂的不再待判
        from app.models import AuditLog
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.control_link_agent")
                       .order_by(AuditLog.id.desc())).first()
        assert a.result == "allowed" and "交接班" not in a.detail   # 审计不记正文


def test_agent_low_confidence_goes_to_exceptions_once(model):  # noqa: F811
    soc = control_link.candidates("SOC")[0][0]
    m = model({"links": [{"id": soc, "confidence": "中"}], "reason": "部分相关"})
    key = _published()
    out, item = _judge(key)
    assert out == "flagged" and not item.control_ids
    with SessionLocal() as db:
        ex = [r for r in control_link.exceptions(db) if r.version.item.import_key == key]
        assert ex and ex[0].findings["candidates"] == [{"id": soc, "confidence": "中"}]
        assert key not in {i.import_key for i, _ in control_link.pending(db)}     # 判过的不重判（续跑标记）
    n = len(m.requests)
    assert _judge(key)[0] == "skipped" and len(m.requests) == n


def test_agent_none_and_enqueue_once(model):  # noqa: F811
    model({"links": [], "reason": "泛泛介绍"})
    key = _published()
    assert _judge(key)[0] == "none"
    _published()
    with SessionLocal() as db:
        from app.models import Job
        for j in db.scalars(select(Job).where(Job.kind == control_link.KIND, Job.status.in_(("queued", "running")))):
            j.status = "done"
        db.commit()
        first = control_link.enqueue_agent(db, created_by="test")
        assert first is not None and control_link.enqueue_agent(db, created_by="test") is None   # 同一时刻只排一个
        db.get(Job, first).status = "done"
        db.commit()


def test_agent_unavailable_demo_and_bad_items_skip(model, monkeypatch):  # noqa: F811
    from types import SimpleNamespace

    from app.agents import call
    key = _published()

    def boom(*a, **k):
        raise call.AgentUnavailable("x")
    monkeypatch.setattr(call, "call", boom)
    assert _judge(key)[0] == "skipped"                                            # 模型不可用：记审计、下次再判
    with SessionLocal() as db:
        from app.models import AuditLog
        a = db.scalars(select(AuditLog).where(AuditLog.action == "kb.control_link_agent")
                       .order_by(AuditLog.id.desc())).first()
        assert a.result == "error"
    demo = SimpleNamespace(completion=SimpleNamespace(demo=True, model="demo"), data={})
    monkeypatch.setattr(call, "call", lambda *a, **k: demo)
    assert _judge(key)[0] == "skipped"                                            # 演示回复不算数
    soc = control_link.candidates("SOC")[0][0]
    real = SimpleNamespace(completion=SimpleNamespace(demo=False, model="m"),
                           data={"links": ["坏的", {"id": soc, "confidence": "随便"}]})
    monkeypatch.setattr(call, "call", lambda *a, **k: real)
    assert _judge(key)[0] == "none"                                               # 格式不对、置信度不合法的丢掉


def test_cli_and_worker_run_link_import_and_agent(model, monkeypatch, capsys):  # noqa: F811
    import argparse

    from app import cli, worker
    from app.core.config import get_settings
    from app.kb import controls
    from app.models import Job
    soc = control_link.candidates("SOC")[0][0]
    model({"links": [{"id": soc, "confidence": "低"}], "reason": "沾边"})
    key = _published()
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind == control_link.KIND, Job.status.in_(("queued", "running")))):
            j.status = "done"
        db.commit()
    assert cli.kb_controls_import(argparse.Namespace()) == 0
    assert cli.kb_control_link(argparse.Namespace(agent=True, exceptions=False)) == 0
    assert "已排 Agent" in capsys.readouterr().out
    _judge(key)
    assert cli.kb_control_link(argparse.Namespace(agent=False, exceptions=True)) == 0
    assert soc in capsys.readouterr().out                                         # 例外列出候选
    with SessionLocal() as db:
        for j in db.scalars(select(Job).where(Job.kind == control_link.KIND, Job.status.in_(("queued", "running")))):
            j.status = "done"
        db.commit()
    _published()
    monkeypatch.setattr(get_settings(), "kb_control_link_agent", True)
    worker._control_link()                                                        # 开了 Agent：补排分批任务
    with SessionLocal() as db:
        assert db.scalar(select(Job.id).where(Job.kind == control_link.KIND, Job.status == "queued")) is not None

    def boom(*a, **k):
        raise RuntimeError("x")
    monkeypatch.setattr(controls, "import_files", boom)
    monkeypatch.setattr(control_link, "backfill", boom)
    monkeypatch.setattr(control_link, "enqueue_agent", boom)
    worker._control_link()                                                        # 各步出错只记日志、不中断


def test_job_handler_runs_a_batch(model):  # noqa: F811
    model({"links": [], "reason": "泛泛介绍"})
    key = _published()
    from app.models import Job
    for _ in range(200):                                                          # 全量跑时库里可能有别的待判条目：逐批判完
        with SessionLocal() as db:
            for j in db.scalars(select(Job).where(Job.kind == control_link.KIND, Job.status == "queued")):
                j.status = "done"
            db.commit()
        control_link._job({}, None)
        with SessionLocal() as db:
            left = control_link.pending(db, 1)
            queued = db.scalar(select(Job.id).where(Job.kind == control_link.KIND, Job.status == "queued"))
            assert (queued is not None) == bool(left)                             # 有剩余才续排下一批
        if not left:
            break
    with SessionLocal() as db:
        assert key not in {i.import_key for i, _ in control_link.pending(db)}


def test_cap_keeps_every_product_by_strength():
    """#948：映射超过上限时不能按字母序截（22239 8.1.10.12 映射 25 个，IRE 排前把 SOC 全挤掉）。"""
    got = control_link.suggest("GB/T 22239-2019 8.1.10.12 安全事件处置", "## GB/T 22239-2019 8.1.10.12 安全事件处置",
                               ref_document="信息安全技术 网络安全等级保护基本要求", ref_code="GB/T 22239-2019")
    assert len(got) == CONTROL_IDS_MAX and got == sorted(got)
    assert "SOC.PRC.02" in got
    assert {c.split(".", 1)[0] for c in got} >= {"SOC", "IRE"}


def test_relink_fingerprint_tracks_link_rule(monkeypatch):
    """挂法规则改了（RULE 换号）指纹要变，relink 才会给已被截过的条目重挂。"""
    before = link_pool.fingerprint()
    monkeypatch.setattr(control_link, "RULE", control_link.RULE + "-x")
    assert link_pool.fingerprint() != before


def test_backfill_links_shadow_candidate_and_keeps_after_promotion():
    """#1172：候选影子期内（还没有现行版本）也按候选版本补挂；晋级后挂载保留，不重挂。"""
    name, *_ = create_user(("knowledge_expert",))
    k = f"cl-{secrets.token_hex(3)}"
    body = "## 做法\n\n依据 GB/T 22239-2019 8.1.7.1 设置安全管理岗位。"
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.username == name))
        importer.import_entry(db, u, parse_entry(_entry(key=k, body=body)))
        item = db.scalar(select(KbItem).where(KbItem.import_key == k))
        item.versions[-1].status = "candidate"
        assert item.current_version_id is None
        db.commit()
        control_link.backfill(db)
        item = db.scalar(select(KbItem).where(KbItem.import_key == k))
        assert item.control_ids == ["SOC.ORG.01"] and item.current_version_id is None
        v = item.versions[-1]
        v.status, v.candidate_result, item.current_version_id = "published", "promoted", v.id
        db.commit()
        control_link.backfill(db)
        assert db.scalar(select(KbItem).where(KbItem.import_key == k)).control_ids == ["SOC.ORG.01"]


def test_confidence_threshold_from_rules():
    """K3（#1228，口径 X12-6）：标签置信 >= 0.8（health_rules_v1.yaml reconcile.label_confidence_min）直接用，低的交人确认；
    Agent 给数值或 高 / 中 / 低 都认。"""
    from app.kb import reconcile

    assert reconcile.load_rules().label_confidence_min == 0.8
    s = control_link.confidence_score
    assert s("高") >= 0.8 > s("中") > s("低") and s("0.85") == 0.85 and s(0.8) == 0.8
    assert s("随便") is None and s("1.5") is None and s(True) is None


def test_agent_numeric_confidence_links_at_threshold(model):  # noqa: F811
    soc, other = [c for c, *_ in control_link.candidates("SOC")[:2]]
    model({"links": [{"id": soc, "confidence": 0.8}, {"id": other, "confidence": "0.79"}], "reason": "讲交接班"})
    out, item = _judge(_published())
    assert out == "linked" and item.control_ids == [soc]


def test_guard_blocked_item_goes_to_exceptions_not_crash(model):  # noqa: F811
    """#1876：条目正文被 guard 判机密级（如 11 位手机号样式串）时，不能把整批任务炸掉，
    也不能每批反复重试；记成低置信例外交知识管理员处理（审计只记类别）。"""
    model({"links": [], "reason": "泛泛介绍"})
    key = _published()
    with SessionLocal() as db:  # 入库时 guard 已拦正文；这里模拟别处拼出的手机号样串（如 #1871 随机编号拼出的）
        v = db.scalar(select(KbItem).where(KbItem.import_key == key)).versions[-1]
        v.body = "## 做法\n\n值班电话 13812345678，交接班时核对告警工单。"
        db.commit()
    out, item = _judge(key)
    assert out == "flagged" and item.control_ids == []
    with SessionLocal() as db:
        assert key not in {i.import_key for i, _ in control_link.pending(db)}
        rec = [r for r in control_link.exceptions(db) if r.version.item.import_key == key]
        assert rec and "手机号" in rec[0].comment and "13812345678" not in rec[0].comment


def test_job_batch_survives_foreign_phone_like_item(model):  # noqa: F811
    """#1876 防回归：同库别的用例留下含手机号样串的待判条目时，分批任务照常跑完，不抛 BlockedError。"""
    model({"links": [], "reason": "泛泛介绍"})
    foreign, mine = _published(), _published()
    with SessionLocal() as db:
        v = db.scalar(select(KbItem).where(KbItem.import_key == foreign)).versions[-1]
        v.body = "## 做法\n\n条目编号拼接 KB-13812345678-x，交接班时核对告警工单。"
        db.commit()
        r = control_link.agent_batch(db, limit=500)
        left = {i.import_key for i, _ in control_link.pending(db)}
    assert r["flagged"] >= 1 and foreign not in left and mine not in left
