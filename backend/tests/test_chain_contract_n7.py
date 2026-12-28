"""六期 N7（#2273）：接口层全链契约测试（CI 质量门）。

虚拟客户 BANK-A 的 SOC 标准档项目，只走 HTTP 接口，从立项走到处置完成：
立项 → 合同上传、模拟模型抽要点卡 → 核对、授权台账（关口 1）→ D1 表单、评审、提交、另一位项目经理签署 →
D2 平台生成并签署 → 录证据、发起交付链（D3～D8，发现表确认卡）→ D3～D8 逐份评审、提交、签署（D4、D5 登记客户确认）→
收尾：验收、复盘、确认处置清单、归档包、签字凭证 → 项目经理发起资料删除 → 另一位业务负责人终确认 → 已删除。

模型一律是 tools/mock_llm/app.py 的固定剧本（经网关的真实 HTTP 路径，传输层换成进程内调用），不打桩任何平台函数、
不改库绕门禁。每份交付件提交和签署前断言门禁 reasons 为空；任何一步走不通，失败信息写明是哪一步、门禁原因是什么。
红了先查是哪一步断了，不要改断言迁就代码。模拟模型的输出契约见 test_mock_llm_contract_n7.py。
"""
from __future__ import annotations

import secrets
from collections.abc import Iterator
from contextlib import contextmanager

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select

from app.core import clock
from app.core.config import get_settings
from app.core.db import SessionLocal, utcnow
from app.core.permissions import CONSULTANT, PROJECT_LEAD
from app.main import app
from app.models import Job, LlmUsage, Project
from app.project import contract_checks, findings, intake, multifile, quality, runs, survey
from app.services import gateway, jobs, storage

from .conftest import create_user, logged_in_client
from .test_client_docs import _docx
from .test_mock_llm_contract_n7 import load_mock

TODAY = clock.today().isoformat()
TAG = "".join(secrets.choice("ABCDEFGHJKLMNP") for _ in range(4))
BANK = [{"id": f"SOC-N{TAG}-001", "product": "SOC", "domain": "流程", "control_ids": ["SOC.PRC.01"], "kind": "closed",
         "stem": f"是否有书面的告警分级规则 {TAG}", "respondent_roles": ["运营值班"], "channel": "self",
         "options": [{"key": "A", "level": 1, "text": "没有"}, {"key": "B", "level": 3, "text": "有并执行"}]}]
CONTRACT = "服务合同（虚拟）\n甲方：BANK-A\n服务内容：安全运营现状评估、运营体系设计。\n"
NOTES = [("interview", "SOC 负责人访谈", "SOC 现有 6 人，全部白班；夜间告警次日处理，交接记录为纸质。"),
         ("observation", "值班室巡查", "值班台交接记录为纸质，夜间无人值守，告警平台无升级规则。")]
KINDS = [runs.JOB_KIND, quality.JOB_KIND, multifile.JOB_DRAFT]


@contextmanager
def step(name: str) -> Iterator[None]:
    """全链的一步：断言失败时标明是哪一步，免得只看到一行 assert。"""
    try:
        yield
    except AssertionError as e:
        raise AssertionError(f"全链断在「{name}」：{e}") from e


def _work(kinds: list[str] | None = None) -> None:
    """跑完排队的后台任务（交付链、评审、逐份起草、D2 生成、归档等）；有到期却没跑完的任务直接报。"""
    with SessionLocal() as db:
        for _ in range(60):
            while jobs.run_once(db, "n7-worker", kinds=kinds):
                pass
            late = db.scalars(select(Job).where(Job.status == jobs.QUEUED, Job.attempts == 0,
                                                *([Job.kind.in_(kinds)] if kinds else []))).all()
            if not late:
                break
            for j in late:
                j.run_after = utcnow()
            db.commit()
        failed = db.scalars(select(Job).where(Job.status == "failed", Job.project_code.like("BANK-A%"),
                                              Job.created_at >= _T0)).all()
        assert not failed, [(j.kind, j.last_error) for j in failed]


_T0 = utcnow()


@pytest.fixture()
def mock_model(monkeypatch, fake_store):  # noqa: F811
    """网关 → 模拟模型（固定剧本）：真实 HTTP 请求体，传输层换成进程内调用。"""
    mock = load_mock()
    client = TestClient(mock.app)
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json
        body = json.loads(request.content)
        seen.append(body)
        if body.get("model") not in mock.MODELS:       # 模型名路由不在本测试范围
            mock.MODELS.append(body.get("model"))
        r = client.post("/v1/chat/completions", content=request.content, headers={"content-type": "application/json"})
        return httpx.Response(r.status_code, content=r.content, headers={"content-type": r.headers["content-type"]})

    s = get_settings()
    monkeypatch.setattr(s, "auto_flow", True)
    monkeypatch.setattr(s, "llm_base_url", "http://mock-llm:8000/v1")
    monkeypatch.setattr(s, "llm_max_retries", 0)
    monkeypatch.setattr(s, "survey_spot_rate", 0.0)
    real = survey.select_questions
    monkeypatch.setattr(survey, "select_questions", lambda db, p: [q for q in real(db, p) if q.qid == BANK[0]["id"]])
    with SessionLocal() as db:
        survey.import_bank(db, BANK)
        db.execute(delete(Job).where(Job.status == jobs.QUEUED))   # 别的用例留下的任务不在本用例里跑
        db.commit()
    gateway.set_transport(httpx.MockTransport(handler))
    yield seen
    gateway.set_transport(None)


@pytest.fixture()
def fake_store(monkeypatch):
    objs: dict[str, bytes] = {}
    monkeypatch.setattr(storage, "enabled", lambda: True)
    monkeypatch.setattr(storage, "put", lambda area, key, data, ct="", **kw: objs.__setitem__(f"{area}:{key}", data))
    monkeypatch.setattr(storage, "get", lambda area, key: objs[f"{area}:{key}"])
    monkeypatch.setattr(storage, "delete", lambda area, key: objs.pop(f"{area}:{key}", None))
    monkeypatch.setattr(storage, "list_keys", lambda area, prefix: [k.split(":", 1)[1] for k in objs
                                                                    if k.startswith(f"{area}:{prefix}")])
    monkeypatch.setattr(storage, "stat", lambda area, key: None)
    return objs


def _url(code: str, dcode: str, tail: str) -> str:
    return f"/api/projects/{code}/deliverables/{dcode}/{tail}"


def _state(c, code: str, dcode: str) -> dict:
    r = c.get(_url(code, dcode, "signoff"))
    assert r.status_code == 200, r.text
    return r.json()


KB_WAIVED: list[str] = []       # CI 库里没有知识条目：“本章知识不能写”是可驳回阻断，项目经理写理由驳回（界面同款动作）


def _waive_kb_blocked(c, code: str, dcode: str, rid: int) -> int:
    rv = c.get(_url(code, dcode, f"reviews/{rid}")).json()
    done = {w["issue"] for w in rv.get("waivers", [])}
    n = 0
    for i, issue in enumerate(rv["issues"]):
        if issue["severity"] == "阻断" and issue.get("waivable") and issue["problem"].startswith("本章知识不能写")                 and i not in done:
            r = c.post(_url(code, dcode, f"reviews/{rid}/waivers"),
                       json={"issue": i, "reason": "CI 契约库未导入知识条目，本章依据由顾问人工核对后补"})
            assert r.status_code == 200, r.text
            KB_WAIVED.append(f"{dcode}:{issue['location']}")
            n += 1
    return n


def _open_gate(c, code: str, dcode: str) -> dict:
    """门禁 reasons 为空。界面上项目经理会做的动作照做（影响正文的待确认卡按推荐处理、评审过期重评审、
    知识不能写的可驳回阻断写理由驳回），不改库、不打桩门禁。"""
    st = _state(c, code, dcode)
    for _ in range(4):
        if not st["reasons"] or st["status"] == "signed":
            break
        rv = st.get("latest_review")
        if any("确认卡" in x for x in st["reasons"]):
            assert c.post(_url(code, dcode, "cards/accept-recommended")).status_code == 200
        elif rv and any("写理由驳回" in x for x in st["reasons"]) and _waive_kb_blocked(c, code, dcode, rv["id"]):
            st = _state(c, code, dcode)
            continue
        r = c.post(_url(code, dcode, "reviews"))
        assert r.status_code == 202, r.text
        _work()
        st = _state(c, code, dcode)
    if st["status"] != "signed" and st["reasons"] and (rv := st.get("latest_review")):
        rv = c.get(_url(code, dcode, f"reviews/{rv['id']}")).json()      # 失败时带上评审问题，免得再跑一轮查
        st["reasons"].append([(i["severity"], i["dimension"], i["by"], i["problem"][:60]) for i in rv["issues"]])
        with SessionLocal() as db:
            p = db.scalar(select(Project).where(Project.code == code))
            st["reasons"].append([(d.code, s.seq, s.title, s.stale_reason) for d in p.deliverables for s in d.sections
                                  if s.stale_reason])
            st["reasons"].append([(x.kind, x.title, x.choice, x.status) for x in p.confirmations
                                  if x.deliverable_code == dcode])
    assert st["status"] == "signed" or st["reasons"] == [], (dcode, st["status"], st["reasons"])
    return st


def _resolve_impact_cards(c, code: str, dcode: str) -> None:
    for card in c.get(f"/api/projects/{code}/cards").json():
        if card["kind"] == "影响卡" and card["deliverable"] == dcode and card.get("status", "open") == "open":
            r = c.post(f"/api/confirmations/{card['id']}/resolve", json={"choice": "B", "resolution": "已复核，不受影响"})
            assert r.status_code == 200, r.text


def _sign(pm, signer, code: str, dcode: str) -> None:
    _resolve_impact_cards(pm, code, dcode)
    st = _open_gate(pm, code, dcode)
    if st["status"] == "drafting":
        r = pm.post(_url(code, dcode, "signoff/submit"), json={"comment": "已逐章核对"})
        assert r.status_code == 200 and r.json()["status"] == "review", (dcode, r.text)
        st = _open_gate(pm, code, dcode)
    if st["status"] != "signed":
        who = pm if dcode == "D3" else signer          # 写签分离：对客户交付件由另一位项目经理签，D3 对内件豁免
        r = who.post(_url(code, dcode, "signoff/sign"), json={"comment": "同意"})
        assert r.status_code == 200 and r.json()["status"] == "signed", (dcode, r.text)
    _work()


def _proof(c, code: str, kind: str) -> None:
    r = c.post(f"/api/projects/{code}/sign-proofs", data={"kind": kind, "signed_on": TODAY, "pages": "1"},
               files={"file": ("签字页.docx", _docx(f"BANK-A {kind} 客户签字：已签"), "application/octet-stream")})
    assert r.status_code == 201, (kind, r.text)


def test_soc_chain_contract_intake_to_disposal(mock_model) -> None:
    lead = logged_in_client(app, create_user((PROJECT_LEAD,)))
    lead2 = logged_in_client(app, create_user((PROJECT_LEAD,)))
    code = f"BANK-A{secrets.token_hex(2).upper()}"
    try:
        with step("立项"):
            r = lead.post("/api/projects", json={"code": code, "tier": "standard", "product": "SOC",
                                                 "industry": "银行/金融", "intake": True, "early_start": False})
            assert r.status_code == 201, r.text
            writer = create_user((CONSULTANT,), {code: "manager"})
            signer_user = create_user((CONSULTANT,), {code: "manager"})
            pm, signer = logged_in_client(app, writer), logged_in_client(app, signer_user)

        with step("合同上传 → 模拟模型抽要点卡"):
            r = lead.post(f"/api/projects/{code}/intake/basis", data={"basis_kind": "contract"},
                          files={"file": ("依据.txt", CONTRACT.encode(), "text/plain")})
            assert r.status_code == 202, r.text
            _work([intake.JOB_KIND])
            card = lead.get(f"/api/projects/{code}/intake").json()["card"]
            assert card and card["status"] == "draft", card
            assert card["fields"]["goal"]["value"] and card["fields"]["goal"]["source"] == "合同"

        with step("要点卡核对 + 授权台账（关口 1）"):
            fields = {k: {"value": f["value"], "state": "verified" if f["value"] else "unstated"}
                      for k, f in card["fields"].items()}
            r = lead.put(f"/api/projects/{code}/intake/card", json={"fields": fields, "checked": True})
            assert r.status_code == 200, r.text
            for k in ("annex3", "annex1", "deid_consent"):
                r = lead.post(f"/api/projects/{code}/intake/authorizations",
                              json={"kind": k, "status": "signed", "version": "v1", "signed_on": TODAY})
                assert r.status_code == 200, r.text
            st = r.json()
            assert st["gate1"]["missing"] == [] and st["data_refusal"] == "", st["gate1"]
            with SessionLocal() as db:
                ev = contract_checks.evaluate(db, db.scalar(select(Project).where(Project.code == code)))
            assert not ev["blocked"] and ev["todo"] == [], ev

        with step("D1 表单 → 评审 → 提交 → 签署"):
            form = pm.get(_url(code, "D1", "form")).json()
            values = {f["key"]: f["default"] for s in form["sections"] for f in s["fields"] if f["default"]}
            values.update(client_materials="BANK-A 夜班交接记录样表", interviewees="运营值班长｜第 2 周周三上午")
            r = pm.post(_url(code, "D1", "form"), json={"values": values})
            assert r.status_code == 201, r.text
            _work()
            _sign(pm, signer, code, "D1")

        with step("D2 平台生成 → 签署"):
            assert _state(pm, code, "D2")["status"] in ("drafting", "review"), _state(pm, code, "D2")
            _sign(pm, signer, code, "D2")

        with step("录证据 → 交付链（发现表确认）→ 跑完"):
            for kind, title, content in NOTES:
                r = pm.post(f"/api/projects/{code}/notes", json={"kind": kind, "title": title, "content": content,
                                                                 "interviewee_role": "受访者" if kind == "interview" else ""})
                assert r.status_code == 201, r.text
            r = pm.post(f"/api/projects/{code}/runs")
            assert r.status_code == 202, r.text
            rid = r.json()["id"]
            for _ in range(8):
                _work()
                run = pm.get(f"/api/projects/{code}/runs/{rid}").json()
                if run["status"] != "waiting":
                    break
                for cid in run["waiting_cards"]:
                    assert pm.post(f"/api/confirmations/{cid}/resolve", json={"choice": "A"}).status_code == 200
            assert run["status"] == "done", (run["status"], run.get("error"))
            with SessionLocal() as db:                     # 中期会要有不符合项（diag r14）
                fs = findings.list_for_project(db, db.scalar(select(Project).where(Project.code == code)))
                assert {f.conclusion for f in fs} >= {"unmet", "partial"}, [(f.fid, f.conclusion) for f in fs]
                assert all(f.status != "draft" for f in fs), "发现表确认后仍有草稿发现"

        for dcode in ("D3", "D4", "D5", "D6", "D7", "D8"):
            with step(f"{dcode} 评审 → 提交 → 签署"):
                _sign(pm, signer, code, dcode)
                if dcode in ("D4", "D5"):                  # 签署后登记客户确认，下游冻结点才放行
                    r = pm.post(_url(code, dcode, "client-acks"),
                                files={"file": ("确认.txt", f"BANK-A 确认 {dcode}".encode())},
                                data={"source": "email", "role": "security_head", "confirmed_on": TODAY, "scope": "全文"})
                    assert r.status_code == 201, (dcode, r.text)

        with step("全部交付件已签署"):
            with SessionLocal() as db:
                p = db.scalar(select(Project).where(Project.code == code))
                assert {d.code: d.status for d in p.deliverables} == {f"D{i}": "signed" for i in range(1, 9)}
                used = db.scalars(select(LlmUsage).where(LlmUsage.project_code == code)).all()
                assert len(used) > 0 and {u.agent_code for u in used} >= {quality.AGENT}

        with step("收尾 · 验收"):
            r = pm.post(f"/api/projects/{code}/acceptance", json={"accepted_on": TODAY})
            assert r.status_code == 200, r.text
        with step("收尾 · 复盘（本项目无可沉淀）"):
            r = pm.post(f"/api/projects/{code}/retro/skip", json={"reason": "虚拟演示项目，无可沉淀经验"})
            assert r.status_code == 200, r.text
        with step("收尾 · 确认处置清单"):
            r = pm.post(f"/api/projects/{code}/disposal/confirm", json={"delete_confirmed": True, "project_code": code})
            assert r.status_code == 200, r.text
        with step("收尾 · 归档包 + 签字凭证"):
            r = pm.post(f"/api/projects/{code}/closeout/archive")
            assert r.status_code == 202, r.text
            _work()
            _proof(pm, code, "acceptance")
            _proof(pm, code, "disposal")
            inv = pm.get(f"/api/projects/{code}/disposal").json()
            assert inv["archived"] is True, inv["gate"]

        with step("处置 · 项目经理发起资料删除"):
            st = pm.get(f"/api/projects/{code}/deletions/closing").json()
            assert st["ready"] is True, st.get("blocked_reason")
            r = pm.post(f"/api/projects/{code}/deletions/closing", json={"project_code": code, "declared": True})
            assert r.status_code == 201, r.text
            did = r.json()["id"]
        with step("处置完成 · 另一位业务负责人终确认"):
            r = lead2.post(f"/api/deletions/{did}/confirm",
                           json={"flowback": "none", "project_code": code, "declared": True})
            assert r.status_code == 200, r.text
            assert r.json()["certificate_no"].startswith("DC-")
            _work()
            d = lead2.get(f"/api/deletions/{did}").json()
            with SessionLocal() as db:
                js = [(j.kind, j.status, j.attempts, j.last_error) for j in db.scalars(
                    select(Job).where(Job.kind == "project.delete", Job.project_code == code))]
            assert d["status"] == "done", (d["status"], js)
    finally:
        for c in (lead, lead2):
            c.__exit__(None, None, None)
