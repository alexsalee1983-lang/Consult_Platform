"""六期 A256（#2138）：e2e 分段种子造数——按关口造出“该关口已放行”的虚拟项目，供全链 e2e（#1963）分段从中间状态开跑。

    docker compose exec backend python -m app.cli e2e-seed --product SOC --stage collect --manager <测试账号>

- 只在开发、测试环境（APP_ENV=dev / test）；生产环境调用即拒绝并审计，不建项目。不新增接口、依赖和迁移。
- 虚拟客户：代号 BANK-<6 位随机>，银行/金融、标准保护；按新立项流程建（与网页“新建项目”一致）。
- 造数一律走服务层（立项、要点卡、授权、全景缺口去向、知识取舍、关口放行、签字凭证、资料台账、交付件、评审、签署、客户确认），
  业务规则照常校验；某一步被规则拦住就停下，输出 {"ok": false, "step", "reason"}，退出码 2。
- 各段累进（后一段包含前一段）：
  gate0   关口 0 已放行（要点卡核对并锁定、授权登记、缺口逐项“不需要”、知识取舍由业务负责人拍板“不等”）→ spec 段 2 启动会；
  gate1   关口① 已放行（范围与计划确认单签字凭证）→ spec 段 3 关口①后：现场调研回收；
  collect 回收完成关口已放行（必需资料标“替代 / 不适用”），项目进分析段 → spec 段 4 D3 / D4 签署导出；
  d4      D3、D4 已签署、D4 已登记客户确认，关口② 可放行 → 中期汇报会及以后。写签分离：须 --writer 另一位成员起草，
          评审在本命令里同步执行（经网关调用模型，测试环境用模拟或外部模型），项目经理签署。
- 成功时 stdout 只输出一行 JSON：{"ok": true, "project", "product", "stage", "manager"}。审计只记代号、段名和结果。
"""
from __future__ import annotations

import argparse
import io
import json
import secrets
import sys
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core import audit
from ..core.config import get_settings
from ..core.db import SessionLocal
from ..core.errors import ServiceError
from ..models import Project, ProjectMember, User

ACTION = "e2e.seed"
STAGES = ("gate0", "gate1", "collect", "d4")
NOTE = "虚拟项目演示不涉及"
CONFIRMER = "security_head"   # client_ack.ROLES：安全负责人（不写姓名）


class Stop(Exception):
    def __init__(self, step: str, reason: Any) -> None:
        super().__init__(step)
        self.step, self.reason = step, reason


def _why(e: ServiceError) -> Any:
    d = e.detail
    if isinstance(d, dict):
        unmet = [str(u.get("label") or u.get("key")) for u in d.get("unmet", []) if isinstance(u, dict)]
        return d.get("message", "") + ("：" + "、".join(unmet) if unmet else "") if (d.get("message") or unmet) else d
    return d


def _step(name: str, fn: Any, *a: Any, **kw: Any) -> Any:
    try:
        return fn(*a, **kw)
    except ServiceError as e:
        raise Stop(name, _why(e)) from None


def _docx(text: str) -> bytes:
    import docx
    d = docx.Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _user(db: Session, name: str) -> User | None:
    return db.scalar(select(User).where(User.username == name)) if name else None


def _gate0(db: Session, pm: User, lead: User | None, p: Project) -> None:
    from ..project import depth, facts, gate0, intake
    _step("contract_card", intake.save_card, db, pm, p, {}, True)
    _step("contract_lock", intake.lock_baseline, db, pm, p)
    for k in intake.required_auths(p):
        _step("authorization", intake.record_auth, db, pm, p, k, "signed", "", date.today())
    _, items, _ = gate0.checklist(db, p)
    for x in items:
        if x["kind"] == "gap" and not x["disposition"]:
            _step("gaps", facts.save, db, pm, p, x["key"], str(x.get("revision") or 0), None, "gap_na", reason=NOTE)
    _, _, k = gate0.checklist(db, p)
    if k["late"] and not k["decided"]:
        if lead is None:
            raise Stop("knowledge", "知识准备度有来不及补的红格，须业务负责人在取舍卡上拍板：用 --lead 指定业务负责人账号")
        _step("knowledge", depth.decide, db, lead, p, "go", "e2e 分段造数：虚拟项目不等补齐")
    _step("gate0", gate0.release, db, pm, p)


def _gate1(db: Session, pm: User, p: Project) -> None:
    from ..project import client_docs, gates
    _step("scope_proof", client_docs.add_proof, db, pm, p, "scope", date.today(), 1, "范围与计划确认单-虚拟.docx",
          _docx("范围与计划确认单（虚拟项目） 甲方签字 盖章"))
    _step("gate1", gates.release, db, pm, p, "1")


def _collect(db: Session, pm: User, p: Project) -> None:
    from ..project import collect_summary, evidence, materials
    # issue 2202：没有任何访谈纪要、已上传资料时，事实清单运行停在“证据不足”卡上，段 4 的 D3 生成不了；补一条虚拟现场观察
    _step("evidence", evidence.add_note, db, pm, p, "observation", "值班室巡查（虚拟）",
          "值班台交接记录为纸质，夜间无人值守，告警由白班次日集中处理。")
    for i in materials.items(p):
        if i.required:
            _step("materials", materials.mark, db, pm, p, i.code, "substitute", NOTE)
    _step("collect", collect_summary.release, db, pm, p)


def _sign(db: Session, pm: User, writer: User, p: Project, code: str) -> None:
    from ..project import deliverables, quality
    from ..services import jobs
    d = deliverables.require_deliverable(db, p, code)
    _step(f"{code}.outline", deliverables.set_outline, db, writer, p, d, ["一、范围与目标", "二、现状与差距", "三、整改建议"])
    for seq, body in enumerate(("本节为虚拟项目演示正文：范围与目标。", "本节为虚拟项目演示正文：现状与差距分析。",
                                "本节为虚拟项目演示正文：整改建议。"), start=1):
        _step(f"{code}.write", deliverables.write_section, db, writer, p, d, seq, body, note="e2e 分段造数")
    r = _step(f"{code}.review", quality.request_review, db, writer, p, d)
    quality.execute_review(r.id, jobs.JobContext(job_id=0, kind=quality.JOB_KIND, attempt=1, project_code=p.code,
                                                 created_by=writer.username))
    db.expire_all()
    d = deliverables.require_deliverable(db, p, code)
    _step(f"{code}.submit", quality.submit, db, writer, p, d)
    _step(f"{code}.sign", quality.sign, db, pm, p, d)


def _d4(db: Session, pm: User, writer: User | None, p: Project) -> None:
    from ..project import client_ack, deliverables
    if writer is None or writer.id == pm.id:
        raise Stop("writer", "写签分离：D3、D4 须由项目经理以外的成员起草，用 --writer 指定另一位测试账号")
    if db.scalar(select(ProjectMember.user_id).where(ProjectMember.project_id == p.id, ProjectMember.user_id == writer.id)) is None:
        db.add(ProjectMember(project_id=p.id, user_id=writer.id, project_role="member", added_by="cli"))
        db.commit()
    for code in ("D3", "D4"):
        _sign(db, pm, writer, p, code)
    d4 = deliverables.require_deliverable(db, p, "D4")
    _step("D4.client_ack", client_ack.add, db, pm, p, d4, role=CONFIRMER, confirmed_on=date.today(), scope="全文",
          source="minutes", filename="客户确认-虚拟.docx", data=_docx("差距分析报告客户确认（虚拟项目） 确认人签字"))


def e2e_seed(args: argparse.Namespace) -> int:
    from ..project import configs
    s = get_settings()
    with SessionLocal() as db:
        if s.app_env not in ("dev", "test"):
            audit.record(db, actor="cli", action=ACTION, result="denied", stage=args.stage, reason="not_test_env")
            db.commit()
            print("e2e-seed 只能在开发和测试环境（APP_ENV=dev / test）使用", file=sys.stderr)
            return 1
        pm = _user(db, args.manager or s.test_account_username)
        if pm is None:
            print(f"没有用户 {args.manager or s.test_account_username or '（未指定 --manager）'}", file=sys.stderr)
            return 1
        lead_name = s.test_lead_username if args.lead is None else args.lead
        lead, writer = _user(db, lead_name), _user(db, args.writer)
        code = f"BANK-{secrets.token_hex(3).upper()}"
        try:
            p = configs.create(db, actor="cli", code=code, tier="standard", manager=pm, product=args.product,
                               industry="银行/金融", intake=True)
        except configs.CreateError as e:
            print(str(e), file=sys.stderr)
            return 1
        n = STAGES.index(args.stage)
        try:
            _gate0(db, pm, lead, p)
            if n >= 1:
                _gate1(db, pm, p)
            if n >= 2:
                _collect(db, pm, p)
            if n >= 3:
                _d4(db, pm, writer, p)
        except Stop as e:
            db.rollback()
            audit.record(db, actor="cli", action=ACTION, result="error", project_code=code, stage=args.stage, step=e.step)
            db.commit()
            print(json.dumps({"ok": False, "project": code, "stage": args.stage, "step": e.step, "reason": e.reason},
                             ensure_ascii=False))
            return 2
        audit.record(db, actor="cli", action=ACTION, result="allowed", project_code=code, stage=args.stage)
        db.commit()
    print(json.dumps({"ok": True, "project": code, "product": args.product, "stage": args.stage, "manager": pm.username},
                     ensure_ascii=False))
    return 0
