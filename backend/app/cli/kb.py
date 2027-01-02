"""运维命令行 · 知识库：投料、核验发布、依据、来源登记、采集、萃取。"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import select

from ..core import audit
from ..core.config import get_settings
from ..core.db import SessionLocal
from ..core.yamlx import yaml_load
from ..core.permissions import roles_of
from ..models import User
from .accounts import SYSTEM_ACTORS


def kb_intake_purge(args: argparse.Namespace) -> int:
    """#906 一次性清理投料残留（如试用机上冒烟测试留下的 smoke.md）：按文件名 + 上传人逐份撤回，记审计。"""
    from ..kb import intake
    with SessionLocal() as db:
        done, kept = intake.purge(db, args.filename, args.uploader, actor="cli", dry_run=args.dry_run)
    verb = "将清理" if args.dry_run else "清理"
    print(f"{verb} {len(done)} 份" + (f"；已起草条目草稿、未清理 {len(kept)} 份：{kept}" if kept else ""))
    return 0


def kb_recheck_scan(args: argparse.Namespace) -> int:
    """立即执行一次使用反馈扫描（worker 每天自动执行）：顾问常删掉 Agent 引用的知识条目标为待复查（二期 B13）。"""
    from ..kb import recheck
    with SessionLocal() as db:
        made = recheck.scan(db, actor="cli")
    print(f"标记待复查 {len(made)} 条" + ("：" + "、".join(made) if made else ""))
    return 0


def kb_auto_renew(args: argparse.Namespace) -> int:
    """立即执行一次到期续期扫描（六期 B81，worker 每天自动执行）。"""
    from ..kb import auto_renew
    with SessionLocal() as db:
        out = auto_renew.scan(db)
    print(f"续期 {len(out['renewed'])} 条，转复核 {len(out['flagged'])} 条，等 Agent 复查 {len(out['waiting'])} 条")
    return 0


def kb_candidate_promote(args: argparse.Namespace) -> int:
    """候选影子期晋级（三期 B24①，worker 每天自动执行）：满 KB_CANDIDATE_DAYS 天且抽检没判不通过的候选转为已发布，
    抽检不通过的退回人工审核。--dry-run 只列出、不改。"""
    from ..kb import candidate
    with SessionLocal() as db:
        r = candidate.promote_due(db, actor="cli", dry_run=args.dry_run)
    head = "（只列出，未改动）" if args.dry_run else ""
    for key, label in (("promoted", "晋级"), ("returned", "退回人工审核"), ("superseded", "已被新版本替代"),
                       ("waiting", "继续候选")):
        items = getattr(r, key)
        print(f"{label}{head} {len(items)} 条" + ("：" + "、".join(items[:50]) if items else ""))
    return 0


def kb_ingest_run(args: argparse.Namespace) -> int:
    """知识入库流水线（#1222）：一次跑完核对、切条核验发布、回归评测（退化整批撤回）、排 Agent 抽检。
    退出码 0 发布或无新资料 / 1 出错 / 2 整批拒收 / 3 评测退化整批撤回。"""
    from pathlib import Path

    from ..kb import ingest_run
    with SessionLocal() as db:
        user = _knowledge_user(db, args.as_user)
        if user is None:
            return 1
        if args.all:
            from ..core.config import get_settings
            if not get_settings().kb_ingest_dir:
                print("没有配置 KB_INGEST_DIR", file=sys.stderr)
                return 1
            dirs = ingest_run.pending_dirs(db)
        else:
            dirs = [Path(args.batch)]
        if not args.all and not dirs[0].is_dir():
            print("回传批次目录不存在", file=sys.stderr)
            return 1
        questions = None if args.no_eval else (Path(args.questions) if args.questions else ingest_run.questions_path())
        code = 0
        for d in dirs:
            r = ingest_run.run(db, user, d, questions=questions)
            acc = "" if r.accuracy is None else f"，回归评测 {r.accuracy:.1%}" + (
                "" if r.previous is None else f"（上一批 {r.previous:.1%}）")
            print(f"批次 {r.batch or '-'}：{r.status}，发布 {r.published}、转人工 {r.manual}、无变化 {r.unchanged}、"
                  f"排抽检 {r.sampled}{acc}" + (f"；{r.reason}" if r.reason else ""))
            for p in r.problems:
                print("  " + p, file=sys.stderr)
            code = max(code, r.exit_code)
        if args.all and not dirs:
            print("没有新的回传批次")
    return code


def kb_batch_rollback(args: argparse.Namespace) -> int:
    """手工整批撤回一个入库批次（#1222）：本批平台核验发布的版本退回人工审核，之前的现行版本恢复。限知识管理员。"""
    from ..core.permissions import KNOWLEDGE_ADMIN
    from ..kb import ingest_run
    with SessionLocal() as db:
        user = _knowledge_user(db, args.as_user)
        if user is None:
            return 1
        if KNOWLEDGE_ADMIN not in roles_of(db, user.id):
            print("只有知识管理员能整批撤回", file=sys.stderr)
            return 1
        n = ingest_run.rollback(db, args.batch, user.username, "manual")
    print(f"批次 {ingest_run.batch_id(args.batch)}：撤回 {n} 个版本，已进例外清单")
    return 0


def kb_ingest_exceptions(args: argparse.Namespace) -> int:  # noqa: ARG001
    """例外清单（#1222）：入库流水线唯一的人工入口。"""
    from ..kb import ingest_run
    with SessionLocal() as db:
        rows = ingest_run.exceptions(db)
    for r in rows:
        print(f"{r['label']}	{r.get('doc_id', '')}	{('v' + str(r['version'])) if 'version' in r else ''}	{r['batch']}")
    print(f"共 {len(rows)} 项")
    return 0


def kb_grade_scan(args: argparse.Namespace) -> int:
    """条目分级（四期 B43，worker 每天自动执行）：按使用信号把条目在候选、可用、推荐之间升降，候选仍有负面信号的标待复查。"""
    from ..kb import grade
    with SessionLocal() as db:
        r = grade.scan(db, actor="cli", dry_run=args.dry_run)
    head = "（只列出，未改动）" if args.dry_run else ""
    for key, label in (("up", "升级"), ("down", "降级"), ("capped", "按封顶压回"), ("recheck", "标待复查")):
        items = getattr(r, key)
        print(f"{label}{head} {len(items)} 条" + ("：" + "、".join(items[:50]) if items else ""))
    return 0


def kb_health_snapshot(args: argparse.Namespace) -> int:
    """知识健康每日快照（六期 B56，worker 每天自动执行）：存当天一份，已有则只打印编号。"""
    from ..kb import health_snapshot
    with SessionLocal() as db:
        snap, made = health_snapshot.take(db, actor="cli")
        print(f"{'已存' if made else '当天已有'}快照 {snap.id}（{snap.snap_date}，规则 {snap.rules_version}，"
              f"产品 {len(snap.cells)} 个）")
    return 0


def kb_discovery_clean(args: argparse.Namespace) -> int:
    """#905 一次性：旧口径下的新增槽位提议（Agent、评测、冒烟检索聚出来的）标“系统噪声已清理”，记审计、不删原记录。"""
    from ..kb import demand_discovery
    with SessionLocal() as db:
        print(f"已标系统噪声已清理 {demand_discovery.clean_noise(db, 'cli')} 张")
    return 0


def kb_slot_check(args: argparse.Namespace) -> int:
    """槽位新格式校验（六期 C10/B65）：格式错误、检查点不存在、适用范围越界都列出；--strict 时列出的产品还有旧格式槽位也算不通过。"""
    from ..kb import slot_spec
    from ..products import config

    found, stats = slot_spec.check_slots()
    problems = config.validate() + found
    for code, st in sorted(stats.items()):
        if st["new"] or st["old"]:
            print(f"{code}：新格式 {st['new']} 个，旧格式 {st['old']} 个")
    for code in args.strict or []:
        if stats.get(code, {}).get("old"):
            problems.append(f"{code} 还有 {stats[code]['old']} 个旧格式槽位")
    for msg in problems:
        print(f"问题：{msg}")
    print("通过" if not problems else f"不通过：{len(problems)} 个问题")
    return 0 if not problems else 1


def kb_basis_clauses(args: argparse.Namespace) -> int:
    """依据条款清单（六期 B71）：产品 × 行业 × 地域到检查点的条款清单，缺映射的单列；--out 写 JSON 明细。"""
    from pathlib import Path

    from ..kb import slot_spec

    r = slot_spec.basis_clauses(args.product, args.industry, args.jurisdiction, deployment=args.deployment)
    print(f"{r['product']} × {r['industry']} × {r['jurisdiction']}：适用检查点 {r['checkpoints']} 个，条款 {r['clauses']} 条，"
          f"缺映射 {len(r['missing'])} 个，不适用 {r['not_applicable']} 个")
    for ref in r["missing"]:
        print(f"缺映射：{ref}")
    if args.out:
        Path(args.out).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def kb_reconcile(args: argparse.Namespace) -> int:
    """知识健康对账试算（六期 B70）：产品 × 行业 × 地域的章节三态与可写率表，交负责人与专家对照直觉调参；--out 写 JSON 明细。"""
    from pathlib import Path

    from ..kb import reconcile

    with SessionLocal() as db:
        eng = reconcile.Engine(db)
        if args.product not in eng.demands:
            print(f"没有产品 {args.product}（或未就绪）")
            return 1
        r = eng.run(args.product, args.industry, args.jurisdiction)
    print(f"{args.product} × {args.industry} × {args.jurisdiction}（规则 {eng.rules.version}）：章节 {r['chapters']}，"
          f"已定义 {r['defined']}，可写 {r['writable']}，可写率 {r['rate']}%，需求已定义率 {r['defined_rate']}%，"
          f"依据层可用率 {r['basis_rate']}%")
    for ch in r["chapter_list"]:
        bad = [f"{s['slot']}({reconcile.LABEL[s['state']]}:{'、'.join(reconcile.REASONS[x] for x in s['reasons'])})"
               for s in ch["slots"] if s["state"] != "ok"]
        print(f"{ch['chapter']}	{reconcile.LABEL[ch['status']]}	{' '.join(bad)}")
    if args.out:
        Path(args.out).write_text(json.dumps(r, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return 0


def kb_signoff_export(args: argparse.Namespace) -> int:
    """#857：导出专家槽位认可、统一域复核结论（开发线 2 据此改 yaml、expert_review: done、升版本）。"""
    from pathlib import Path

    from ..kb import expert_signoff
    with SessionLocal() as db:
        out = expert_signoff.export(db)
    text = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        print(text)
    print(f"槽位结论 {sum(len(v) for v in out['slots'].values())} 条，统一域复核 {len(out['domains'])} 份", file=sys.stderr)
    return 0


def kb_control_link(args: argparse.Namespace) -> int:
    """条目按引到的条款补挂控制项（#744，worker 每天自动执行）：只补 control_ids 为空的，幂等。"""
    from ..kb import control_link
    with SessionLocal() as db:
        r = control_link.backfill(db, actor="cli")
        print(f"扫描 {r['scanned']} 条，补挂控制项 {r['linked']} 条")
        if args.agent:
            job = control_link.enqueue_agent(db, created_by="cli")
            print(f"已排 Agent 按清单判断挂接任务 #{job}（分批续跑）" if job else "Agent 挂接：没有待判条目或已有任务在排队")
        if args.exceptions:
            for r2 in control_link.exceptions(db):
                c = "、".join(f"{x['id']}({x['confidence']})" for x in r2.findings.get("candidates", []))
                print(f"{r2.version.item.doc_id}	{c}")
    return 0


def kb_controls_import(args: argparse.Namespace) -> int:
    """导入控制项目录（#744，worker 每天自动执行）：knowledge/controls/v0.yaml 与 mappings_v0.yaml，幂等。"""
    from ..kb import controls
    with SessionLocal() as db:
        added = controls.import_files(db)
    print("新增 控制项 {controls}、检查点 {checkpoints}、框架 {frameworks}、映射 {mappings}".format(**added))
    return 0


def kb_control_reduce(args: argparse.Namespace) -> int:
    """#2390：删减或降级控制项 / 检查点（产品专家认可，进审计）。"""
    from ..kb import controls
    with SessionLocal() as db:
        try:
            out = controls.reduce(db, args.code, version=args.version, checkpoint=args.checkpoint, action=args.action,
                                  actor=args.actor, approver=args.approver, reason=args.reason)
        except controls.ControlDataError as e:
            print(f"拒收：{e}")
            return 1
    print(f"{out['code']}：{out['from']} → {out['to']}（{out['approver']} 认可）")
    return 0


def kb_mapping_import(args: argparse.Namespace) -> int:
    """#2390：导入扩展映射批次（新视角 / 新映射）：核认可人后导入，进审计。"""
    from ..kb import controls
    catalog = yaml_load(Path(args.catalog).read_text(encoding="utf-8"))
    mappings = yaml_load(Path(args.mappings).read_text(encoding="utf-8"))
    with SessionLocal() as db:
        try:
            added = controls.import_batch(db, catalog, mappings, actor=args.actor)
        except controls.ControlDataError as e:
            print(f"拒收：{e}")
            return 1
    print("新增 控制项 {controls}、检查点 {checkpoints}、框架 {frameworks}、映射 {mappings}".format(**added))
    return 0


def kb_review_backfill(args: argparse.Namespace) -> int:
    """积压补跑自动审核（四期 A45，负责人 2026-11-28“执行吧”）：B43 上线前已在审的公开资料版本，按提交时的
    同一分流补跑一次——交知识审核 Agent 的排 kb.agent_review（后台执行，命令里不调模型），其余按程序规则跑
    合规自动关；已有 Agent 审核或合规记录、已在队列里的跳过（幂等）。抽检、暂停规则照旧；审计只记计数。
    五期 A94 批量草稿初审：TPL / POL 一并排 Agent 初审（公开 BMK、PIT 按第二级自动发布，#1240、#1848）（只出意见），依据原文 SRC 按程序规则初审；
    --dry-run 另按初审去向和合规例外分类计数。"""
    from ..kb import agent_review, compliance_auto, disposition, prereview
    from ..models import Job, KbVersion

    auto = get_settings().kb_agent_auto_publish
    if getattr(args, "retry_temp", False):        # #2319：mock 期没判成的知识审核 Agent 记录重审
        with SessionLocal() as db:
            n = disposition.retry_temp(db, "cli", apply=not args.dry_run)
        print(f"模型不可用类没判成、待重审 {n} 条（只统计，未写库）" if args.dry_run else f"已重排知识审核 Agent {n} 条")
        return 0
    with SessionLocal() as db:
        queued = {json.loads(j.payload).get("version_id") for j in db.scalars(
            select(Job).where(Job.kind == "kb.agent_review", Job.status.in_(("queued", "running"))))}
        to_agent: list[KbVersion] = []
        to_rules: list[KbVersion] = []
        to_src: list[KbVersion] = []
        for v in db.scalars(select(KbVersion).where(KbVersion.status == "in_review", KbVersion.source_type == "public")
                            .order_by(KbVersion.id)):
            if (auto and agent_review.eligible(v)) or agent_review.prereview(v):
                if v.id not in queued and not any(r.review_role == agent_review.ROLE for r in v.reviews):
                    to_agent.append(v)
                continue
            if compliance_auto.applicable(v) and not any(
                    r.review_role in (compliance_auto.ROLE, compliance_auto.FLAG_ROLE) for r in v.reviews):
                to_rules.append(v)
            if prereview.src_due(v):
                to_src.append(v)
        if args.limit:
            to_agent = to_agent[:args.limit]
            to_rules = to_rules[:max(args.limit - len(to_agent), 0)]
            to_src = to_src[:max(args.limit - len(to_agent), 0)]
        if args.dry_run:
            pending = [v for v in db.scalars(select(KbVersion).where(KbVersion.status == "in_review"))
                       if not any(r.review_role == "content" and r.decision == "approve" for r in v.reviews)]
            kinds, exc = prereview.breakdown(db, pending, auto)
            print(f"待补跑：交知识审核 Agent {len(to_agent)} 条、合规自动关 {len(to_rules)} 条、"
                  f"依据原文规则初审 {len(to_src)} 条（只统计，未写库）")
            print(f"待内容审核 {len(pending)} 条，按初审去向：" + "；".join(
                f"{label} {kinds[k]}" for k, label in prereview.BUCKETS.items() if kinds[k]))
            if exc:
                print("合规例外（留知识管理员）：" + "；".join(
                    f"{compliance_auto.EXCEPTIONS.get(k, k)} {n}" for k, n in exc.most_common()))
            return 0
        for v in to_agent:
            agent_review.enqueue(db, v, created_by="cli")
        passed = flagged = 0
        for v in to_rules:
            exc_keys = compliance_auto.run(db, v)
            passed, flagged = passed + (exc_keys == []), flagged + bool(exc_keys)
            db.commit()
        src_ok = src_flag = 0
        for v in to_src:
            failed = prereview.src_run(db, v)
            src_ok, src_flag = src_ok + (failed == []), src_flag + bool(failed)
        audit.record(db, actor="cli", action="kb.review_backfill", result="allowed", agent_queued=len(to_agent),
                     compliance_passed=passed, compliance_exceptions=flagged, src_prereview_ok=src_ok,
                     src_prereview_flag=src_flag)
    print(f"已排知识审核 Agent {len(to_agent)} 条；合规自动关通过 {passed} 条、例外留知识管理员 {flagged} 条；"
          f"依据原文初审未见问题 {src_ok} 条、有问题留人 {src_flag} 条")
    return 0



def kb_ref_backfill(args: argparse.Namespace) -> int:
    """六期 #1295：按 #1288 条目处理清单补文号、更正依据文件名、法律免文号重跑初审、下线；--dry-run 只计数。"""
    from pathlib import Path

    from ..kb import ref_backfill

    plan = Path(args.plan)
    if not plan.is_file():
        print("清单文件不存在", file=sys.stderr)
        return 1
    try:
        rows = ref_backfill.read_plan(plan.read_bytes())
    except ref_backfill.PlanError as e:
        print(str(e), file=sys.stderr)
        return 1
    with SessionLocal() as db:
        user = _knowledge_user(db, args.as_user)
        if user is None:
            return 1
        rep = ref_backfill.run(db, user, rows, apply=not args.dry_run)
    head = "（只统计，未写库）" if args.dry_run else ""
    print(f"清单 {len(rows)} 行{head}：" + "；".join(rep.lines()))
    if rep.suspended:
        print(f"自动发布暂停：{rep.suspended}，初审通过的转专家成批认可")
    if rep.sampled:
        print(f"抽检 {len(rep.sampled)} 条")
    return 0


def kb_sample_agent(args: argparse.Namespace) -> int:
    """六期 #1173：sample_state=pending 的依据原文（platform）版本排一次 kb.sample_agent 批量任务。"""
    from ..kb import agent_sample

    with SessionLocal() as db:
        if getattr(args, "why", False):            # #2468：待抽检按去向计数（只读，只输出条数）
            import json

            by = agent_sample.breakdown(db)
            print(json.dumps({"total": sum(by.values()), "by_reason": by,
                              "labels": {k: agent_sample.REASONS[k] for k in by}}, ensure_ascii=False))
            return 0
        if getattr(args, "calib_stats", False):    # #2331：校准比例只读统计
            st = agent_sample.calib_stats(db)
            share = st["calibrated"] / st["decided"] if st["decided"] else 0.0
            print(f"校准统计（只读）：设定比例 {st['rate']:.0%}；全量 Agent 结论 {st['decided']} 条、校准 "
                  f"{st['calibrated']} 条（{share:.1%}）；其中仍待抽检 {st['pending_decided']} 条、校准 "
                  f"{st['pending_calibrated']} 条（非校准结论已生效离开待抽检，只看待抽检会全是校准）；"
                  f"等知识专家事后复核 {st['waiting']} 条；旧口径挂起可放行 {st['releasable']} 条（--calib-release）")
            return 0
        if getattr(args, "calib_release", False):  # #2332 方案 B：旧口径挂起的校准记录一次性放行（只放 Agent 判通过的）
            k = agent_sample.release_calib(db, "cli", apply=not args.dry_run)
            print(f"可放行校准记录（Agent 判通过、仍待抽检、未人工复核）{k} 条"
                  + ("（只统计，未写库）" if args.dry_run else "，已按 Agent 结论生效，仍待知识专家事后复核"))
            return 0
        drop = list(getattr(args, "drop", None) or [])
        if drop:                                   # #2320：误落的临时记录
            k = agent_sample.drop_temp(db, "cli", drop, apply=not args.dry_run)
            print(f"误落临时记录 {k} 条" + ("（只统计，未写库）" if args.dry_run else "，已删除"))
        if getattr(args, "retry_temp", False):     # #2319：mock 期没下结论的重判次数归零
            k = agent_sample.retry_temp(db, "cli", apply=not args.dry_run)
            print(f"模型不可用类没下结论 {k} 条" + ("（只统计，未写库）" if args.dry_run else "，重判次数已归零"))
        n = len(agent_sample.due(db))
        on, why = agent_sample.enabled(db)
        acc = agent_sample.accuracy(db)
        print(f"待 Agent 抽检 {n} 条；校准 {acc['checked']} 次、一致 {acc['agree']} 次")
        if not on:
            print(f"未排队：{why}")
            return 1
        if args.dry_run or not n:
            return 0
        agent_sample.enqueue(db, "cli")
    print(f"已排队 {n} 条")
    return 0


def kb_sample_analysis(args: argparse.Namespace) -> int:
    """#2347：抽检不通过归类取数（默认，只读）；已发布依据层随机抽 N 条估缺陷率（--estimate，只估不生效）；
    按轮次汇总（--report）。只输出计数和批次号，不输出评语原文和条款正文。"""
    import json

    from ..kb import defect_estimate

    with SessionLocal() as db:
        if args.report:
            print(json.dumps(defect_estimate.report(db, args.report), ensure_ascii=False, indent=1))
            return 0
        if args.estimate is not None:
            if args.dry_run:
                print(f"已发布依据层现行版本 {len(defect_estimate.population(db))} 条（只统计，未排队）")
                return 0
            run, pop, n = defect_estimate.enqueue(db, "cli", args.estimate, args.seed)
            if not run:
                print("没有已发布的依据层版本，未排队")
                return 1
            print(f"轮次 {run}：总体 {pop} 条、随机抽 {n} 条已排队（只估不生效，不进暂停窗口）；"
                  f"做完用 --report {run} 汇总")
            return 0
        print(json.dumps(defect_estimate.fail_table(db), ensure_ascii=False, indent=1))
    return 0


def kb_agent_backfill(args: argparse.Namespace) -> int:
    """issue 1986 积压回扫：在审、适用知识审核 Agent（eligible / advisory）却没有 Agent 审核记录的版本各补排一次 kb.agent_review。"""
    from ..kb import agent_review, source_fill

    from collections import Counter

    from ..models import KbVersion

    with SessionLocal() as db:
        adm: Counter = Counter()          # #2506：在审准入分布，Agent 之外的都是人工卡（须人担责的单列）
        for v in db.scalars(select(KbVersion).where(KbVersion.status == "in_review")):
            adm[(v.item.doc_type, agent_review.admission(v))] += 1
        print(f"在审准入（共 {sum(adm.values())} 条）：")
        for (dt, k), n in sorted(adm.items(), key=lambda x: -x[1]):
            print(f"  {dt}	{agent_review.ADMISSION[k]}	{n}")
        due = source_fill.backlog(db)
        ids = {x.id for x in due}
        stuck: Counter = Counter()        # #2506 A2：已审核通过（含平台初审未见问题）仍在审的，按去向计数
        for v in db.scalars(select(KbVersion).where(KbVersion.status == "in_review")):
            if any(r.review_role == agent_review.ROLE and r.decision == "approve" for r in v.reviews):
                stuck[(v.item.doc_type, "补排 Agent" if v.id in ids else agent_review.ADMISSION[agent_review.admission(v)][:12])] += 1
        print(f"已审核通过未流出 {sum(stuck.values())} 条：" + ("、".join(f"{d}（{k}）{n}" for (d, k), n in sorted(stuck.items())) or "无"))
        kinds: dict[str, int] = {}
        for v in due:
            kinds[v.item.doc_type] = kinds.get(v.item.doc_type, 0) + 1
        print(f"待补排 {len(due)} 条；按类型：" + ("、".join(f"{k} {n}" for k, n in sorted(kinds.items())) or "无"))
        if args.dry_run:
            print("dry-run：未排队")
            return 0
        queued = sum(agent_review.enqueue(db, v, created_by="cli") is not None for v in due)
    print(f"已补排 {queued} 条")
    return 0


def kb_source_fill_backfill(args: argparse.Namespace) -> int:
    """issue 2027 SRC 积压回扫：不重跑清单入库，在审、没有补全记录、核验没过的规则全是 Agent 能补的原件
    每份排一个 kb.source_fill；--dry-run 按原因打印计数。
    #2065：--ingest 按 KB_INGEST_DIR（或给的目录）下的回传批次重建清单回扫流水线入库的；每次先打印在审 SRC 按入库路径的分布。
    #2059：清单和 --ingest 都不给时按库内在审 SRC 回扫，到 --dir（下载目录根）下所有清单里按名称、原网址找原件。
    #2106：不带 --dry-run 时只排后台回扫任务 kb.source_fill_backfill 即返回；--dry-run 本进程核、逐批打印进度，出错非零退出。"""
    from pathlib import Path

    from ..core.config import get_settings
    from ..kb import source_fill

    ingest = args.ingest
    if ingest == "":
        ingest = get_settings().kb_ingest_dir
    if ingest is None and not args.dir:
        print("给 --dir（带清单时是原件目录，不带时是下载目录根），或用 --ingest 回扫入库流水线批次", file=sys.stderr)
        return 1
    if ingest is not None and not (ingest and Path(ingest).is_dir()):
        print("入库批次目录不存在（KB_INGEST_DIR 没配或目录不在）", file=sys.stderr)
        return 1
    if ingest is None and ((args.manifest and not Path(args.manifest).is_file()) or not Path(args.dir).is_dir()):
        print("清单文件或资料目录不存在", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        o = source_fill.origins(db)
        print("在审 SRC 按入库路径（条）：" + "、".join(f"{v} {o[k]}" for k, v in source_fill.ORIGINS.items()),
              flush=True)
        if o["stuck"]:
            print("已有补全记录的卡点（条）：" + "、".join(
                f"{source_fill.stuck_label(k)} {n}" for k, n in sorted(o["stuck"].items())), flush=True)
        paused = source_fill.available(db)
        if paused:
            print(f"自动发布暂停：{paused}，Agent 补全通过的也转人工")
        if not args.dry_run:
            return _source_fill_backfill_enqueue(db, args, ingest)
        try:
            r = _source_fill_backfill_dry(db, args, ingest)
        except Exception as e:  # noqa: BLE001  #2106：不再无声结束，错误类型上 stderr、非零退出
            print(f"回扫出错：{type(e).__name__}", file=sys.stderr)
            return 1
    passed = sum(1 for q in r.queue if not q[2])
    print(f"会交 Agent 补全 {len(r.queue)} 份（{sum(n for *_, n in r.queue)} 条）；已有补全记录 {r.done} 条"
          + (f"；其中核验已全过、不调模型直接发布 {passed} 份" if passed else ""))
    print("不适用（份）：" + ("、".join(f"{source_fill.SKIP_REASONS[k]} {n}" for k, n in sorted(r.reasons.items()))
                          or "无"))
    if ingest is None and not args.manifest:
        print("库内在审 SRC 不交 Agent（条）：" + ("、".join(f"{source_fill.SKIP_REASONS[k]} {n}"
                                                    for k, n in sorted(r.left.items())) or "无"))
    print("dry-run：未排队")
    if r.reasons.get("error"):
        print(f"告警：{r.reasons['error']} 份原件解析或核对出错（错误类型见上方日志）", file=sys.stderr)
        return 1
    return 0


def _source_fill_backfill_enqueue(db, args: argparse.Namespace, ingest: str | None) -> int:
    """#2106：大目录同步解析会被杀、无声结束——改为排后台回扫任务即返回（每个回传批次一个；库内回扫按名称分段续排），
    worker 逐批核对、排 kb.source_fill，每批一条审计 kb.source_fill_backfill。"""
    from pathlib import Path

    from ..kb import source_fill

    kw = {"limit": args.limit, "retry_code": args.retry_code}
    if ingest is not None:
        payloads = [source_fill.backfill_payload("ingest", "cli", path=str(bd), **kw)
                    for bd in source_fill.ingest_batches(Path(ingest).resolve())]
    elif args.manifest:
        payloads = [source_fill.backfill_payload("manifest", "cli", path=str(Path(args.manifest).resolve()),
                                                 src_dir=str(Path(args.dir).resolve()), **kw)]
    else:
        payloads = [source_fill.backfill_payload("db", "cli", src_dir=str(Path(args.dir).resolve()), **kw)]
    for p in payloads:
        source_fill.enqueue_backfill(db, p)
    print(f"已排队回扫任务 {len(payloads)} 个（{source_fill.BACKFILL_JOB}）：worker 后台逐批核对原件、排 "
          f"{source_fill.JOB}；进度看审计 {source_fill.BACKFILL_JOB}（每批一条）与 {source_fill.JOB} 任务数"
          + ("；--limit 按每个回扫任务计" if args.limit is not None else ""))
    return 0


def _source_fill_backfill_dry(db, args: argparse.Namespace, ingest: str | None):
    """dry-run 仍在本进程里核，但逐批打印进度（flush），出错计数不中断。"""
    from pathlib import Path

    from ..kb import source_fill

    r = source_fill.Backfill()
    if ingest is not None:
        batches = source_fill.ingest_batches(Path(ingest))
        for i, bd in enumerate(batches, 1):
            b = source_fill.ingest_batch(db, bd, args.retry_code, args.limit)
            print(f"批次 {i}/{len(batches)} {bd.name}：会交 {len(b.queue)} 份，不适用 {sum(b.reasons.values())} 份",
                  flush=True)
            r.merge(b)
            if args.limit is not None and len(r.queue) >= args.limit:
                break                              # #2115：够 --limit 就不再扫后面的批次
    elif args.manifest:
        r = source_fill.src_backlog(db, Path(args.manifest), Path(args.dir), args.retry_code, args.limit)
    else:
        after, i = None, 0
        while True:
            i += 1
            b = source_fill.src_backlog_db(db, Path(args.dir), args.retry_code, after=after, size=source_fill.DB_CHUNK)
            print(f"第 {i} 段：会交 {len(b.queue)} 份，不适用 {sum(b.reasons.values())} 份", flush=True)
            r.merge(b)
            if not b.cursor or (args.limit is not None and len(r.queue) >= args.limit):
                break
            after = b.cursor
    return source_fill._queue(db, r, "cli", args.limit, True)


def kb_flow(args: argparse.Namespace) -> int:
    """#2272 N5：五环节流入 / 流出 / 存量与近 6 小时停滞环节（只读、只出条数）；有停滞返回 1。"""
    import json

    from ..kb import flow_beat

    if getattr(args, "daily", None):                       # #2350：最近 N 份日报，结果单判连续达标用
        with SessionLocal() as db:
            reports = flow_beat.recent_reports(db, args.daily)
        if args.json:
            print(json.dumps({"reports": reports}, ensure_ascii=False))
        else:
            for r in reports:
                print(r["day"] + "：" + "；".join(f"{flow_beat.LABELS[s]} 出 {r['flows'].get(s, {}).get('out', 0)}"
                                                  f" 存 {r['flows'].get(s, {}).get('stock', 0)}" for s in flow_beat.STAGES))
        return 0 if reports else 1
    with SessionLocal() as db:
        fl = flow_beat.flows(db, args.hours)
        bad = flow_beat.stalled(flow_beat.flows(db, flow_beat.STALL_HOURS))
        tips = flow_beat.hints(db, bad)                    # #2345：停滞的可能配置原因
    if args.json:
        print(json.dumps({"hours": args.hours, "flows": fl, "stalled_6h": bad, "hints": tips}, ensure_ascii=False))
    else:
        for s in flow_beat.STAGES:
            print(f"{flow_beat.LABELS[s]}：入 {fl[s]['in']}、出 {fl[s]['out']}、存量 {fl[s]['stock']}"
                  + (f"（等人工 {fl[s]['manual']}）" if "manual" in fl[s] else ""))
        t = fl["terminal"]                                 # #2349：终态流量分项
        print(f"published_{args.hours}h={t['published']} rejected_{args.hours}h={t['rejected']} "
              f"resubmitted_{args.hours}h={t['resubmitted']}")
        print("近 6 小时零流出：" + ("、".join(flow_beat.LABELS[s] for s in bad) or "无"))
        for t in tips:
            print("可能原因：" + t)
    return 1 if bad else 0


def kb_disposition(args: argparse.Namespace) -> int:
    """#2186：在审逐条定去向报数，不记原文；无去向（不变式破坏）返回 1。"""
    import json

    from ..kb import disposition

    with SessionLocal() as db:
        got = disposition.execute(db, "cli") if getattr(args, "apply", False) else disposition.summary(db)
    if args.json:
        print(json.dumps(got, ensure_ascii=False))
    else:
        by = got["by_kind"]
        assert isinstance(by, dict)
        print(f"在审 {got['total']}：" + "、".join(f"{disposition.LABELS[k]} {by[k]}" for k in disposition.KINDS)
              + f"；无去向 {got['none']}")
        if "agent_no_record" in got:
            print(f"Agent 补全中没有补全记录的 SRC {got['agent_no_record']}（#2268 口径应为 0）")
        mr = got.get("manual_by_reason") or {}
        assert isinstance(mr, dict)
        print(f"人工卡按原因（须人担责 {got.get('human_required', 0)}）："
              + "、".join(f"{disposition.MANUAL_REASONS[k]} {n}" for k, n in mr.items() if n))
        ab = got.get("aged_by_kind") or {}
        assert isinstance(ab, dict)
        print(f"在审超 {disposition.AGED_DAYS} 天未流出 {got.get('aged', 0)}（#2504）："
              + ("、".join(f"{disposition.LABELS[k]} {n}" for k, n in ab.items() if n) or "无"))
        fb = got.get("flag_return_by") or {}
        assert isinstance(fb, dict)
        print("Agent 已审存疑按类别退回起草端（#2504）："
              + ("、".join(f"{disposition.FLAG_LABELS.get(k, k)} {n}" for k, n in sorted(fb.items())) or "无")
              + (f"；本轮批次 {got['return_batch']} 退回 {got.get('flag_returned', 0)}" if got.get("return_batch") else ""))
        cb = got.get("fill_code_by") or {}
        assert isinstance(cb, dict)
        cd = got.get("fill_code_docs") or {}
        assert isinstance(cd, dict)
        print(f"文号永久卡点重采 / 驳回 {sum(cb.values())} 条、原件 {sum(cd.values())} 份（#2270、#2298）："
              + ("、".join(f"{disposition.source_fill.CODE_CHECKS.get(k, k)} {n} 条 / {cd.get(k, 0)} 份"
                          for k, n in sorted(cb.items())) or "无"))
    return 1 if got["none"] else 0


def kb_disposition_undo(args: argparse.Namespace) -> int:
    """#2504：按批次撤回程序退回（Agent 已审存疑退回起草端）；不带 --apply 只计数。"""
    from ..kb import disposition

    with SessionLocal() as db:
        got = disposition.undo_returns(db, args.batch, "cli", apply=args.apply)
    print(f"批次 {got['batch']}：可撤回 {got['total']} 条，跳过 {got['skipped']} 条（已有新版本或已下线）"
          + ("，已撤回" if got["applied"] else "，未写入（加 --apply 撤回）"))
    return 0


def kb_disposition_republish(args: argparse.Namespace) -> int:
    """#2511：整批撤回且补全已通过的在审版本逐条回发布；不带 --apply 只计数。只出条数与批次号。"""
    from ..kb import disposition

    with SessionLocal() as db:
        got = disposition.republish(db, "cli", apply=args.apply)
    print(f"整批撤回可回发布 {got['total']} 条（抽检已通过 {got['passed']}、须重抽检 {got['resample']}），"
          f"等自动发布恢复 {got['wait']} 条，抽检不通过驳回 {got['rejected']} 条"
          + (f"；已执行，回发布批次 {got['batch'] or '无'}（kb-disposition-undo --batch 可撤回）" if got["applied"]
             else "；未写入（加 --apply 执行）"))
    return 0


def kb_disposition_check(args: argparse.Namespace) -> int:
    """#2269：读最近一轮在审去向审计，停滞、人工卡超时须人或超过 --hours 小时没跑一轮的，每条打印一行告警并返回 1
    （scripts/kb_disposition_check.sh 每小时调，发统筹群）。只出条数。"""
    from ..kb import disposition

    with SessionLocal() as db:
        lines = disposition.check(db, max_hours=args.hours)
    for line in lines:
        print(line)
    if not lines:
        print("知识在审去向无停滞、无超时人工卡")
    return 1 if lines else 0


def kb_disposition_owner(args: argparse.Namespace) -> int:
    """#2300：须人担责的人工卡挑最老的 --n 条（默认 10）打印成一段推负责人（kb_disposition_check.sh 每天调一次）；
    有条目返回 1，没有返回 0。"""
    from ..kb import disposition

    with SessionLocal() as db:
        got = disposition.owner_digest(db, n=args.n)
    print(json.dumps(got, ensure_ascii=False) if args.json else disposition.owner_text(got))
    return 1 if got["items"] else 0


def kb_reject_reconcile(args: argparse.Namespace) -> int:
    """#2243：驳回已记、状态仍在审的版本，只报条数和版本编号，不记原文。"""
    from ..kb import disposition

    with SessionLocal() as db:
        got = disposition.reconcile_rejected(db, "cli", apply=args.apply)
    ids = got["versions"]
    assert isinstance(ids, list)
    print(f"驳回未落状态 {got['total']} 条" + ("，已改为已驳回" if got["applied"] else "（只列出，加 --apply 才改）")
          + (f"：{'、'.join(map(str, ids[:50]))}{' 等' if len(ids) > 50 else ''}" if ids else ""))
    return 0


def kb_source_fill_stats(args: argparse.Namespace) -> int:
    """#2115：补全连续空转（最近 N 次既没发布也没转人工）或回扫解析出错，返回 1 供看门狗告警。"""
    from ..kb import source_fill

    with SessionLocal() as db:
        stalled, errors = source_fill.stall(db, args.batches), source_fill.recent_errors(db, args.hours)
        got = source_fill.progress(db, args.hours)
    print(f"近 {args.hours} 小时：进候选 {got['candidate']}、发布 {got['published']}（按 candidate_since / published_at；"
          f"自动发布是就地改状态，created_at 新增 {got['created']} 不代表发布量）")
    code = 0
    if stalled:
        print(f"告警：补全空转——最近 {args.batches} 次 kb.source_fill 既没发布也没转人工，先查原件路径映射和自动发布暂停原因")
        code = 1
    if errors:
        print(f"告警：近 {args.hours} 小时回扫有 {errors} 份原件解析或核对出错（错误类型见 worker 日志）")
        code = 1
    return code


def kb_fill_guard_stats(args: argparse.Namespace) -> int:
    """#2143：在审 SRC 补全卡在机密级的按 guard 命中类别统计（只读），供判误报；只出类别与计数。"""
    from ..kb import source_fill

    with SessionLocal() as db:
        s = source_fill.guard_stats(db)
    print(f"在审 SRC 补全卡在机密级 {s['total']} 条：补全时已记类别 {s['recorded']}、旧记录按条目正文重算命中 "
          f"{s['recomputed']}、重算未命中 {s['clean']}（原件全文命中、切条正文不含）")
    for k in sorted(s["versions"], key=lambda k: -s["versions"][k]):
        print(f"  {k}：{s['versions'][k]} 条，命中 {s['hits'][k]} 次")
    return 0


def kb_fill_guard_recheck(args: argparse.Namespace) -> int:
    """#2152：卡在机密级的在审 SRC 按现行 guard 重检；默认 dry-run，--apply 才写。只出条数、类别与次数。"""
    from ..kb import source_fill

    with SessionLocal() as db:
        s = source_fill.guard_recheck(db, args.operator, apply=args.apply)
    head = "已写入" if args.apply else "dry-run（未写库，加 --apply 才写）"
    print(f"{head}：在审 SRC 补全卡在机密级 {s['total']} 条，现行机密级检测重检未命中、放回补全 {s['released']} 条，"
          f"仍卡住 {s['kept']} 条（其中补全时原件全文已记类别 {s['recorded']} 条）")
    print(f"  放回里命中只有电子邮箱、手机号（补全时脱敏，#2317）{s['contacts']} 条")
    for k in sorted(s["versions"], key=lambda k: -s["versions"][k]):
        print(f"  {k}：{s['versions'][k]} 条，命中 {s['hits'][k]} 次")
    if args.apply and s["released"]:
        print(f"已排 SRC 积压回扫 {s['queued']} 个（0 表示已有回扫在排队或执行，放回的条目由它或下一轮每日回扫重排）")
    return 0


def kb_evidence_fill_stats(args: argparse.Namespace) -> int:
    """#2110：近 N 小时 kb.evidence_fill 做完的去向计数；做完了却一条没发布判空转，返回 1 供看门狗告警。"""
    from ..kb import evidence_fill, source_fill

    with SessionLocal() as db:
        s = evidence_fill.stats(db, hours=args.hours)
        paused = source_fill.available(db)
    print(f"近 {args.hours} 小时补依据做完 {sum(s.values())} 条：" + "、".join(
        f"{evidence_fill.OUTCOMES.get(k, k)} {n}" for k, n in s.items() if n))
    if paused:
        print(f"自动发布暂停：{paused}")
    if evidence_fill.idle(s):
        print("告警：空转——做完的条目一条没发布（暂停、转人工或空跑），先查自动发布暂停原因")
        return 1
    return 0


def kb_evidence_fill_backfill(args: argparse.Namespace) -> int:
    """issue 2055 非 SRC 在审回扫：已有 Agent 审核意见、依据为空或用途 / 输入 / 步骤没答的条目各排一个 kb.evidence_fill；
    --dry-run 按原因打印计数。"""
    from ..kb import evidence_fill, source_fill

    with SessionLocal() as db:
        r = evidence_fill.backfill(db, operator="cli", limit=args.limit, dry_run=args.dry_run)
        paused = source_fill.available(db)
    print(f"会交 Agent 补依据 {len(r.queue)} 条；要补："
          + ("、".join(f"{evidence_fill.NEED_LABELS[k]} {n}" for k, n in sorted(r.needs.items())) or "无"))
    print("不适用（条）：" + ("、".join(f"{evidence_fill.SKIP_REASONS[k]} {n}" for k, n in sorted(r.reasons.items()))
                          or "无"))
    print(f"已在队列（排队中或执行中，不重复排）：{r.reasons.get('queued', 0)} 条")
    if paused:
        print(f"自动发布暂停：{paused}，补全通过的也转人工")
    print("dry-run：未排队" if args.dry_run else f"已排队 {len(r.queue)} 条")
    return 0


def kb_agent_review_rerun(args: argparse.Namespace) -> int:
    """积压重跑（四期试用缺陷，负责人 2026-11-25 同意）：待审版本里，规则预判上线前知识审核 Agent 判
    “不重复、不冲突”没过的，各排一次 kb.agent_review（rerun）。--dry-run 只按规则预判类别打印计数，不排队。
    自动发布照常受抽检和 KB_AGENT_AUTO_PUBLISH / 抽检不通过率暂停约束。"""
    from ..kb import agent_review, conflict_rules
    from ..models import KbVersion
    from ..services import jobs as _jobs

    with SessionLocal() as db:
        due = [v for v in db.scalars(select(KbVersion).where(KbVersion.status == "in_review").order_by(KbVersion.id))
               if (agent_review.eligible(v) or agent_review.advisory(v)) and conflict_rules.rerun_due(v)]
        if args.limit:
            due = due[:args.limit]
        if args.dry_run:
            verdicts: dict[str, int] = {}
            kinds: dict[str, int] = {}
            for v in due:
                pre = conflict_rules.prejudge(db, v)
                verdicts[pre.verdict] = verdicts.get(pre.verdict, 0) + 1
                for r in pre.relations:
                    kinds[r.kind] = kinds.get(r.kind, 0) + 1
            print(f"待重跑 {len(due)} 条（只统计，未排队）")
            print("按结论：" + ("、".join(f"{k} {n}" for k, n in sorted(verdicts.items())) or "无"))
            print("按相近条目关系：" + ("、".join(f"{k} {n}" for k, n in sorted(kinds.items())) or "无"))
            return 0
        queued = [_jobs.enqueue(db, "kb.agent_review", {"version_id": v.id, "rerun": True}, created_by="cli",
                                max_attempts=3) for v in due]
    print(f"已排队重跑 {len(queued)} 条")
    return 0


def kb_source_split(args: argparse.Namespace) -> int:
    """依据原文切条（二期 B7）：按下载清单把公开资料机械切成 SRC 条目文件，不入库、不调模型。"""
    from pathlib import Path

    from ..kb import batches, sources

    r = sources.split_all(Path(args.manifest), Path(args.dir), Path(args.out))
    total = 0
    for d in r.docs:
        total += d.entries
        extra = f"，退回 {d.rejected} 条（见 _rejected/）" if d.rejected else ""
        print(f"{d.title}（{d.mode}）：{d.entries} 条{extra}" + (f"；{d.message}" if d.message else ""))
        if d.failed:
            print("  核验未通过（kb-source-publish 会转人工审核）：" + "；".join(sources.VERIFY_RULES[k] for k in d.failed))
    for s in r.skipped:
        print(f"跳过：{s}", file=sys.stderr)
    batches.record_cli("split", "cli", {"docs": len(r.docs), "entries": total,
                                       "rejected": sum(d.rejected for d in r.docs)}, args.dir)
    print(f"共 {len(r.docs)} 份、{total} 条，写到 {args.out}；核对后用 kb-import {args.out} --as <知识专家> --submit 导入")
    return 0 if total else 1


def kb_reg_lifecycle(args: argparse.Namespace) -> int:
    """法规生命周期（三期 B26）：按日期切换依据现行状态、处理替代关系，列出受影响条目与交付件计数。"""
    from datetime import date

    from ..kb import reg_lifecycle as rl

    try:
        day = date.fromisoformat(args.date) if args.date else date.today()
    except ValueError:
        print(f"日期格式应为 YYYY-MM-DD：{args.date}", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        r = rl.run(db, day, apply=not args.dry_run, actor="cli", only=set(args.doc) if args.doc else None)
    print(rl.format_report(r))
    return 0


def kb_basis_reconcile(args: argparse.Namespace) -> int:
    """依据变更对账（五期 B31）：季度人工清单与自动检测（B25、B26）对一次账；有漏项退出码 2。"""
    from datetime import date
    from pathlib import Path

    from ..kb import basis_reconcile as br

    path = Path(args.manifest)
    if not path.is_file():
        print(f"清单不存在：{path}", file=sys.stderr)
        return 1
    try:
        day = date.fromisoformat(args.date) if args.date else date.today()
    except ValueError:
        print(f"日期格式应为 YYYY-MM-DD：{args.date}", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        r = br.reconcile(db, path.read_bytes(), day, actor="cli")
    print(br.format_result(r))
    for s in r.skipped:
        print(f"跳过：{s}", file=sys.stderr)
    return 0 if r.consistent else 2


def kb_basis_check(args: argparse.Namespace) -> int:
    """依据变更登记（二期 B5）：季度官网核对清单与库内依据比对；--apply 自动登记时效变更。"""
    import json
    from pathlib import Path

    from ..kb import basis_change as bc
    from ..kb import batches

    path = Path(args.manifest)
    if not path.is_file():
        print(f"清单不存在：{path}", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        user = _knowledge_user(db, args.as_user)
        if user is None:
            return 1
        try:
            r = bc.check(db, user, path.read_bytes(), apply=args.apply)
        except bc.BasisChangeError as e:
            print(str(e), file=sys.stderr)
            return 1
    for f in r.findings:
        if f.kind == bc.UNCHANGED:
            continue
        ids = "、".join(f.applied or f.doc_ids)
        print(f"  {bc.KIND_NAMES[f.kind]}  第 {f.line} 行 {f.code or f.title}" + (f"  [{ids}]" if ids else "")
              + (f"  —— {f.detail}" if f.detail else ""))
    for s in r.skipped:
        print(f"跳过：{s}", file=sys.stderr)
    c = r.counts()
    batches.record_cli("basis", args.as_user, {**c, "apply": bool(args.apply)}, args.manifest)
    print("合计：" + "，".join(f"{bc.KIND_NAMES[k]} {n}" for k, n in c.items() if n)
          + ("；时效变更已登记并发布" if args.apply else "；未登记，确认后加 --apply"))
    if args.out:
        Path(args.out).write_text(json.dumps(r.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


def kb_ref_check(args: argparse.Namespace) -> int:
    """知识引用校验基线（三期 B15）：快照交付件、导出脚注、对话里的知识引用，--compare 对比上一次快照，退化时退出码 2。"""
    import json
    from pathlib import Path

    from ..kb import refcheck

    before = None
    if args.compare:
        path = Path(args.compare)
        if not path.is_file():
            print(f"快照不存在：{path}", file=sys.stderr)
            return 1
        before = json.loads(path.read_text(encoding="utf-8"))
    with SessionLocal() as db:
        snap = refcheck.snapshot(db, signed_only=args.signed_only)
        r = refcheck.compare(before, snap) if before is not None else None
        c = snap["counts"]
        sha = refcheck.snapshot_sha(snap)
        audit.record(db, actor="cli", action="kb.ref_check", result="error" if r and r.regressed else "allowed",
                     refs=c.get("found", 0) + c.get("unresolved", 0), unresolved=c.get("unresolved", 0),
                     signed_unresolved=c.get("signed_unresolved", 0), snapshot_sha=sha,
                     signed_only=args.signed_only, **({"compare": r.to_json()} if r else {}))
    print("快照：" + "，".join(f"{k} {v}" for k, v in sorted(c.items())) + f"；哈希 {sha}")
    if args.snapshot:
        Path(args.snapshot).write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已写入 {args.snapshot}（含项目 id，只留在本机，不提交）")
    if r is None:
        return 0
    print(f"对比：一致 {r.consistent}，前后都解析不到 {r.both_missing}，退化 {r.regressed}，新增解析到 {r.new_found}，"
          f"记录已不在 {r.removed}")
    if r.missing_refs:
        print("前后都解析不到：" + "、".join(r.missing_refs))
    if r.regressed:
        print("退化：" + "、".join(r.regressed_refs), file=sys.stderr)
        return 2
    return 0


def _knowledge_user(db, username: str):
    from ..kb import review

    user = db.scalar(select(User).where(User.username == username))
    if user is None or not user.is_active:
        print(f"用户 {username} 不存在或已停用", file=sys.stderr)
        return None
    if not review.is_knowledge_user(db, user):
        print(f"用户 {username} 不是知识专家或知识管理员", file=sys.stderr)
        return None
    return user


def kb_import(args: argparse.Namespace) -> int:
    from pathlib import Path

    from ..kb import batches, importer

    path = Path(args.dir)
    if not path.is_dir():
        print(f"目录不存在：{path}", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        user = _knowledge_user(db, args.as_user)
        if user is None:
            return 1
        try:
            results = importer.import_dir(db, user, path, submit=args.submit, ai_baseline=args.ai_baseline)
        except importer.rv.ReviewError as e:
            print(str(e), file=sys.stderr)
            return 1
    label = {"created": "新建", "revised": "修订", "unchanged": "无变化", "skipped": "跳过", "error": "失败"}
    for r in results:
        where = f" {r.doc_id}" if r.doc_id else ""
        print(f"  {label.get(r.action, r.action)}  {r.file}{where}" + (f"  —— {r.message}" if r.message else ""))
    counts = {k: sum(1 for r in results if r.action == k) for k in label}
    batches.record_cli("import", args.as_user, {**counts, "total": len(results), "submit": bool(args.submit)}, args.dir)
    print(("AI 基线草稿（虚拟数据免去标识，一位非作者知识专家拍板）" if args.ai_baseline else "") +
          "合计：" + "，".join(f"{label[k]} {n}" for k, n in counts.items() if n) +
          ("；已提交审核，仍需双人审核后发布" if args.submit else "；均为草稿，在审批队列提交审核"))
    return 2 if counts["error"] else 0


def kb_export(args: argparse.Namespace) -> int:
    """导出已发布的公开知识（连同审核记录和哈希），交生产环境 kb-import-export 导入（app/kb/transfer.py）。"""
    from pathlib import Path

    from ..kb import transfer

    with SessionLocal() as db:
        user = _knowledge_user(db, args.as_user)
        if user is None:
            return 1
        try:
            r = transfer.export(db, user, Path(args.out), include_company=args.include_company)
        except transfer.TransferError as e:
            print(str(e), file=sys.stderr)
            return 1
    print(f"导出 {r.count} 条到 {r.out}")
    print(f"清单哈希（导入时用 --sha256 原样提供，经测试机以外的渠道交给生产运维）：{r.manifest_sha256}")
    return 0


def kb_import_export(args: argparse.Namespace) -> int:
    """生产环境导入 kb-export 的导出包：先校验哈希，再自动核验，通过的保留原审核人发布，其余转审核。"""
    from pathlib import Path

    from ..kb import transfer

    with SessionLocal() as db:
        user = _knowledge_user(db, args.as_user)
        if user is None:
            return 1
        try:
            results = transfer.import_export(db, user, Path(args.dir), args.sha256)
        except transfer.TransferError as e:
            print(f"校验未通过，整批不导入：{e}", file=sys.stderr)
            return 2
    label = {"published": "核验发布", "review": "转审核", "draft": "留作草稿", "unchanged": "无变化",
             "skipped": "跳过", "error": "失败"}
    for o in results:
        if o.action != "unchanged":
            why = "、".join(transfer.RULES.get(f, f) for f in o.failed)
            print(f"  {label.get(o.action, o.action)}  {o.file} {o.doc_id}" + (f"  —— 未通过：{why}" if why else "")
                  + (f"  —— {o.message}" if o.message else ""))
    counts = {k: sum(1 for o in results if o.action == k) for k in label}
    print("合计：" + "，".join(f"{label[k]} {n}" for k, n in counts.items() if n))
    return 2 if counts["error"] else 0


def kb_reconfirm_scan(args: argparse.Namespace) -> int:
    """立即扫描复审到期的公开知识条目，排知识审核 Agent 复查（worker 每小时自动执行；复查本身在 worker 里做）。"""
    from ..kb import reconfirm_agent
    with SessionLocal() as db:
        made = reconfirm_agent.scan_due(db)
    print(f"排知识审核 Agent 复查 {len(made)} 条（结果见知识审批页“复审到期”）")
    return 0


def kb_source_registry(args: argparse.Namespace) -> int:
    """来源登记表导出（三期 B16）：试用、正式的来源，供采集机按表抓取；候选、降级、停用不下发。"""
    import csv
    import json

    from ..kb import source_registry
    with SessionLocal() as db:
        rows = source_registry.export_for_collector(db)
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    cols = ["code", "name", "url", "host", "status", "license", "authority_kind", "authority_level"]
    w = csv.DictWriter(sys.stdout, fieldnames=cols)
    w.writeheader()
    w.writerows(rows)
    return 0


def kb_source_seed(args: argparse.Namespace) -> int:
    """来源批量登记（四期 B25）：按资料仓的已批准来源清单（CSV）登记为候选或试用，规则与审计同页面登记。

    已登记的地址跳过；坏行报行号、不影响其他行。转正式仍须另一位知识管理员在页面批准，本命令不做。
    """
    import csv
    from pathlib import Path

    from ..kb import review as rv
    from ..kb import source_registry as sr
    from ..models import KbSource

    path = Path(args.csv)
    if not path.is_file():
        print("来源清单文件不存在", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == args.as_user))
        if user is None or not user.is_active:
            print(f"用户 {args.as_user} 不存在或已停用", file=sys.stderr)
            return 1
        if not rv.is_knowledge_user(db, user):
            print("只有知识专家、知识管理员能登记来源", file=sys.stderr)
            return 1
        made = skipped = 0
        bad: list[str] = []
        with path.open(encoding="utf-8-sig", newline="") as f:
            for n, row in enumerate(csv.DictReader(f), start=2):
                url = (row.get("url") or "").strip()
                if url and db.scalar(select(KbSource.id).where(KbSource.url == url)) is not None:
                    skipped += 1
                    continue
                try:
                    src = sr.create(db, user, name=row.get("name") or "", url=url, license=row.get("license") or "",
                                    authority_kind=(row.get("authority_kind") or "").strip(),
                                    publisher=row.get("publisher") or "", note=row.get("note") or "")
                    if args.to == "trial" and src.status == "candidate":    # 官方域名的已自动转正式（四期 B43）
                        sr.transition(db, user, src.code, "trial", "批量登记（资料仓已批准来源清单）")
                except sr.SourceError as e:
                    db.rollback()
                    bad.append(f"第 {n} 行：{e.detail}")
                    continue
                made += 1
    print(f"来源批量登记：新登记 {made} 个（{sr.STATUS_LABELS[args.to]}），跳过 {skipped} 个已登记，坏行 {len(bad)} 个")
    for line in bad:
        print(line, file=sys.stderr)
    return 3 if bad else 0


def _retire_logged(db, doc_id: str) -> bool:
    from ..models import AuditLog
    return db.scalar(select(AuditLog.id).where(AuditLog.action == "kb.retire",
                                               AuditLog.detail.like(f'%"doc_id": "{doc_id}"%')).limit(1)) is not None


def kb_retire(args: argparse.Namespace) -> int:
    """#2532：以知识管理员账号下线条目（会话同时连主库与知识区库，审计写主库，审计失败整体回滚）；
    --audit-only 给已下线但缺 kb.retire 审计的条目补记（只记条目号、操作人、原因，detail 标 backfill），可重复执行。"""
    from ..core.permissions import KNOWLEDGE_ADMIN
    from ..kb import review
    from ..models import KbItem

    reason, by = args.reason.strip(), (args.by or "").strip()
    if not reason:
        print("--reason 不能为空", file=sys.stderr)
        return 1
    if not by or ":" in by or by.lower() in SYSTEM_ACTORS:
        print("--by 须是真实知识管理员的个人账号，不能用系统账号", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == by))
        if user is None or not user.is_active:
            print(f"用户 {by} 不存在或已停用", file=sys.stderr)
            return 1
        if KNOWLEDGE_ADMIN not in roles_of(db, user.id):
            print(f"用户 {by} 不是知识管理员", file=sys.stderr)
            return 1
        q = select(KbItem).order_by(KbItem.id)
        q = (q.where(KbItem.doc_id.in_(args.doc_id)) if args.doc_id
             else q.where(KbItem.import_key.like(f"{args.import_key_prefix}-%")))
        items = list(db.scalars(q))
        missing = sorted(set(args.doc_id) - {i.doc_id for i in items})
        done = skip_retired = skip_logged = skip_live = 0
        for item in items:
            if args.audit_only:
                if not item.retired:
                    skip_live += 1
                elif _retire_logged(db, item.doc_id):
                    skip_logged += 1
                else:
                    done += 1
                    if not args.dry_run:
                        audit.record(db, actor=user.username, action="kb.retire", result="allowed",
                                     doc_id=item.doc_id, reason=reason[:200], backfill=True)
            elif item.retired:
                skip_retired += 1
            else:
                done += 1
                if not args.dry_run:
                    review.retire(db, user, item, reason)
    will = "将" if args.dry_run else ""
    if args.audit_only:
        print(f"{will}补记审计 {done} 条，已有审计跳过 {skip_logged} 条，未下线跳过 {skip_live} 条")
    else:
        print(f"{will}下线 {done} 条，已下线跳过 {skip_retired} 条")
    if missing:
        print(f"未找到条目：{'、'.join(missing)}", file=sys.stderr)
        return 1
    return 0


def kb_source_transition(args: argparse.Namespace) -> int:
    """来源状态流转（四期 A48）：以指定的真实知识管理员账号执行，逐条只调 source_registry.transition()。

    --by 必须是已存在、启用、有知识管理员角色的个人账号，不许缺省、不许系统账号（platform:* 等）代批；
    转正式照旧不能是登记人本人。批量时任一失败不影响其他，最后汇总，有失败退出码 3。--dry-run 只校验不写库。
    审计由 transition() 记（编号、状态、操作人、理由长度），不记理由原文。
    """
    from pathlib import Path

    from ..core.permissions import KNOWLEDGE_ADMIN
    from ..kb import source_registry as sr

    if args.codes_file:
        path = Path(args.codes_file)
        if not path.is_file():
            print("来源码文件不存在", file=sys.stderr)
            return 1
        codes = [ln.strip() for ln in path.read_text(encoding="utf-8-sig").splitlines() if ln.strip()]
    else:
        codes = [args.code.strip()] if args.code.strip() else []
    if not codes:
        print("须给 --code 或 --codes-file", file=sys.stderr)
        return 1
    by = (args.by or "").strip()
    if not by or ":" in by or by.lower() in SYSTEM_ACTORS:
        print("--by 须是真实知识管理员的个人账号，不能缺省或用系统账号", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == by))
        if user is None or not user.is_active:
            print(f"用户 {by} 不存在或已停用", file=sys.stderr)
            return 1
        if KNOWLEDGE_ADMIN not in roles_of(db, user.id):
            print(f"用户 {by} 不是知识管理员", file=sys.stderr)
            return 1
        ok = 0
        failed: list[str] = []
        for code in codes:
            try:
                if args.dry_run:
                    src = sr.check_transition(db, user, code, args.to, args.reason)
                    print(f"{code}：可以从{sr.STATUS_LABELS[src.status]}转{sr.STATUS_LABELS[args.to]}（dry-run 未写库）")
                else:
                    src = sr.transition(db, user, code, args.to, args.reason)
                    print(f"{code}：已转{sr.STATUS_LABELS[src.status]}")
                ok += 1
            except sr.SourceError as e:
                db.rollback()
                failed.append(f"{code}：{e.detail}")
    print(f"来源状态流转{'（dry-run）' if args.dry_run else ''}：成功 {ok}，失败 {len(failed)}")
    for line in failed:
        print(line, file=sys.stderr)
    return 3 if failed else 0


def kb_acquire_sources(args: argparse.Namespace) -> int:
    """知识源清单（三期 B25①）：来源确认队列的缺口经网关交 kb-builder 列清单，程序核对后写成 JSON 供来源确认。"""
    import json
    from pathlib import Path

    from ..kb import source_list
    with SessionLocal() as db:
        try:
            rep = source_list.suggest(db, actor=args.as_user or "cli")
        except source_list.SourceListError as e:
            print(str(e), file=sys.stderr)
            return 1
    Path(args.out).write_text(json.dumps(rep.to_json(), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"知识源清单：{len(rep.rows)} 行，需登记来源 {len(rep.needs_registration)} 行，丢弃 {rep.problems or 0}"
          + ("（演示模式，未接入模型）" if rep.demo else ""))
    return 0


def extraction_week(args: argparse.Namespace) -> int:
    """经验萃取一轮（四期 F4③）：超时收尾 → 3 类信号 → 三道过滤 → 派题（每人每周 ≤ 3 题）；只打印计数。"""
    from ..project import extraction_trigger as et
    with SessionLocal() as db:
        r = et.run_week(db, actor="cli")
        st = et.stats(db)
    print("经验萃取：" + "，".join(f"{k}={v}" for k, v in r.items()) + f"；跳过率 {st['skip_rate']:.0%}")
    return 0


def silent_mining(args: argparse.Namespace) -> int:
    """工作痕迹静默萃取一轮（五期 B46，每月一次）：五类痕迹 → 过滤 → 候选做法派给知识专家；只打印计数。"""
    from ..project import silent_mining as sm
    with SessionLocal() as db:
        r = sm.run_month(db, actor="cli")
    print("静默萃取：" + "，".join(f"{k}={v}" for k, v in r.items()) + ("" if sm.enabled() else "（开关未开）"))
    return 0


def interview_plan(args: argparse.Namespace) -> int:
    """萃取访谈排期一轮（六期 B49，每月一次）：每产品最多 1 次，选题、选人、备提纲；只打印计数。"""
    from ..project import interview as iv
    with SessionLocal() as db:
        r = iv.plan_month(db, actor="cli")
    print("萃取访谈：" + "，".join(f"{k}={v}" for k, v in r.items()) + ("" if iv.enabled() else "（开关未开）"))
    return 0


def survey_import(args: argparse.Namespace) -> int:
    """调研题库导入（四期 E2①）：整批校验后按题号增改；只打印计数。"""
    from pathlib import Path

    from ..project import survey
    try:
        with SessionLocal() as db:
            added, updated = survey.import_bank(db, [q for f in args.files for q in survey.load_bank_file(Path(f))])
    except survey.SurveyError as e:
        print(f"题库未导入：{e.detail}")
        return 1
    print(f"调研题库：新增 {added}，更新 {updated}")
    return 0


def kb_acquire_now(args: argparse.Namespace) -> int:
    """立即全量采集（四期，负责人 11-27）：新正式来源登记首采缺口并放大 cap 排计划；下发包仍由 kb-acquire-dispatch 出。"""
    from datetime import date

    from ..kb import gap_pool
    with SessionLocal() as db:
        out = gap_pool.first_collect(db, date.today(), cap=args.cap)
    print("立即全量：" + "，".join(f"{k}={v}" for k, v in out.items()))
    return 0


def kb_acquire_dispatch(args: argparse.Namespace) -> int:
    """采集下发包导出（三期 B25③）：本周“直接采集”的缺口，只含网址与采集规则，交采集机。"""
    import json
    from pathlib import Path

    from ..kb import gap_pool
    with SessionLocal() as db:
        try:
            pkg, code = gap_pool.dispatch_with_pack(db, limit=args.max or gap_pool.dispatch_limit(db))
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 1
    Path(args.out).write_text(json.dumps(pkg, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"下发包已写出：{len(pkg['tasks'])} 个网址" + (f"，包号 {code}" if code else ""))
    return 0


def kb_acquire_import(args: argparse.Namespace) -> int:
    """采集回传批次导入（三期 B25③）：先核对清单、哈希、白名单，通过才关缺口；带 --manifest 时接着走 kb-source-publish。
    #2541：整批导入成功（返回 0）就把这一批从“回传批次连续失败”报警卡上去掉——重传或删 .fail 行后重导时脚本不再记 ok。"""
    rc = _acquire_import(args)
    if rc == 0:
        from pathlib import Path

        from ..kb import gap_loop
        with SessionLocal() as db:
            gap_loop.return_stuck(db, Path(args.batch).name, ok=True, actor="cli")
    return rc


def _acquire_import(args: argparse.Namespace) -> int:
    from pathlib import Path

    from ..kb import gap_pool
    batch = Path(args.batch)
    if not batch.is_dir():
        print("回传批次目录不存在", file=sys.stderr)
        return 1
    if (args.manifest or args.auto_manifest) and not args.as_user:
        print("带 --manifest / --auto-manifest 入库时必须指定 --as", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        report, closed = gap_pool.import_return(db, batch)
    if not report.ok:
        print("回传批次核对未通过，整批不入库：" + "；".join(report.problems[:20]), file=sys.stderr)
        return 2
    print(f"回传批次核对通过：{report.count} 个文件，关闭缺口 {closed} 个"
          + (f"，{report.manual} 个取不到的转需人工下载" if report.manual else "")
          + (f"，{report.unavailable} 个失败满 3 次标暂无可用来源" if report.unavailable else "")
          + (f"；栏目页 {len(report.listing)} 个（不入库），解析出正文网址 {report.next_round} 个进下一轮下发包"
             if report.listing else ""))

    def intake(stored: int | None) -> None:                # 四期 B41⑥：入库数为 0 或正文率低 → 报警卡
        from ..kb import gap_loop

        with SessionLocal() as db:
            if gap_loop.check_intake(db, batch, report, stored, actor="cli") is not None:
                print("本批入库异常（入库数为 0 或正文率低于门槛），已推入库报警卡给知识管理员", file=sys.stderr)

    if args.auto_manifest:
        import tempfile

        with SessionLocal() as db:
            text, unmatched = gap_pool.publish_manifest(db, batch, skip=set(report.listing))
        if unmatched:
            print(f"{len(unmatched)} 个文件找不到正式来源，未入库（先在来源登记表登记后重导）：" + "、".join(unmatched[:20]))
        if len(text.splitlines()) <= 1:
            intake(0)
            return 0
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8") as fh:
            fh.write(text)
        args.manifest = fh.name
    if not args.manifest:
        intake(None)
        return 0
    if not args.as_user:
        print("带 --manifest 入库时必须指定 --as", file=sys.stderr)
        return 1
    counts: dict[str, int] = {}
    rc = kb_source_publish(argparse.Namespace(manifest=args.manifest, dir=str(batch), as_user=args.as_user,
                                              report=args.report, counts=counts))
    if rc == 0:
        intake(counts["stored"] if "stored" in counts else None)
        from datetime import date

        from ..kb import basis_downgrade
        from ..services import jobs
        with SessionLocal() as db:            # 六期 B59：回传入库当天再跑法规生命周期，作废类变化随即降级并复审
            jobs.enqueue(db, basis_downgrade.SWEEP_KIND, {"day": date.today().isoformat()}, created_by="cli",
                         max_attempts=2)
    return rc


def kb_gap_manual(args: argparse.Namespace) -> int:
    """登记“需人工下载”缺口（四期 B25）：资料仓 backlog 里自动取不到的条目，进知识审批页“需人工下载”清单。"""
    from ..kb import acquisition, gap_pool

    with SessionLocal() as db:
        try:
            g = gap_pool.mark_manual(db, args.key.strip(), args.reason, create=True, event_ref=args.ref, actor="cli")
        except ValueError as e:
            print(str(e), file=sys.stderr)
            return 1
    print(f"缺口 {g.id} 已转需人工下载（{acquisition.MANUAL_REASONS[args.reason]}）")
    return 0


def kb_watch_feed(args: argparse.Namespace) -> int:
    """#1556：资料仓变化监测记录近几天的“有变化 / 取不到”进缺口池（直接采集 / 需人工下载），可反复跑不重复登记。"""
    from datetime import date
    from pathlib import Path

    from ..kb import watch_feed

    f = Path(args.csv)
    if not f.is_file():
        print("变化监测记录不存在", file=sys.stderr)
        return 1
    today = date.fromisoformat(args.today) if args.today else date.today()
    rows = watch_feed.parse(f.read_text(encoding="utf-8-sig"), today, days=args.days)
    with SessionLocal() as db:
        out = watch_feed.feed(db, rows, actor="cli")
    print(f"变化监测：有变化 {out['changed']}，转需人工下载 {out['manual']}，白名单外 {out['outside']}，已登记 {out['duplicate']}")
    return 0


def kb_source_publish(args: argparse.Namespace) -> int:
    """依据原文自动核验发布（二期 B10）：从原件切条、核验，通过的由平台自动发布并抽检，没通过的转人工审核。"""
    import json
    from pathlib import Path

    from ..kb import autopublish, batches, sources

    manifest, src = Path(args.manifest), Path(args.dir)
    if not manifest.is_file() or not src.is_dir():
        print("清单文件或资料目录不存在", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        user = _knowledge_user(db, args.as_user)
        if user is None:
            return 1
        if getattr(args, "supersede_pending", False):           # 四期 A46：先作废未动过的在审旧版
            apply = bool(getattr(args, "yes", False))
            outs = autopublish.supersede_pending(db, user, manifest, src, apply=apply)
            verb = "已作废" if apply else "将作废"
            for o in outs:
                print(f"{o.title}：{verb} {o.superseded}，跳过已发布 {o.skip_published}，跳过人工动过 {o.skip_human}，"
                      f"其他 {o.other}" + (f"；{o.message}" if o.message else ""))
            print(f"合计：{verb} {sum(o.superseded for o in outs)}，跳过已发布 {sum(o.skip_published for o in outs)}，"
                  f"跳过人工动过 {sum(o.skip_human for o in outs)}")
            if not apply:
                print("dry-run：未改库；确认后加 --yes 作废并按新清单重跑")
                return 0
        dry = bool(getattr(args, "dry_run", False))
        r = autopublish.run(db, user, manifest, src, dry_run=dry)
    if dry:                                                    # issue 1986：回扫先出按原因的计数
        n = {k: sum(getattr(d, k) for d in r.docs) for k in ("published", "agent", "manual", "recollect", "unchanged")}
        print(f"dry-run（未改库）：自动发布 {n['published']}，交 Agent 补全 {n['agent']}，转人工 {n['manual']}，"
              f"退回重采 {n['recollect']}，无变化 {n['unchanged']}，疑似改标题整份跳过 {r.routes().get('renamed', 0)} 份，"
              f"正文重复跳过 {sum(d.duplicate for d in r.docs)}，原件预检不收 {sum(d.confidential for d in r.docs)}")  # #2629
        reasons: dict[str, int] = {}
        for d in r.docs:
            if d.manual:
                for k in d.failed or ["suspended"]:
                    reasons[k] = reasons.get(k, 0) + d.manual
        print("转人工按规则（条）：" + ("、".join(f"{k} {v}" for k, v in sorted(reasons.items())) or "无"))
        return 0
    if r.suspended:
        print(f"自动发布已暂停（{r.suspended}），本批全部转人工审核")
    for d in r.docs:
        print(f"{d.title}：自动发布 {d.published}，转人工 {d.manual}，无变化 {d.unchanged}"
              + (f"，交 Agent 补全 {d.agent}" if d.agent else "")
              + (f"，已下线跳过 {d.retired}" if d.retired else "")
              + (f"，正文与已发布重复跳过 {d.duplicate}" if d.duplicate else "")
              + (f"，原件预检命中整份不收 {d.confidential}" if d.confidential else "")
              + (f"，退回 {d.rejected}（不入库）" if d.rejected else "") + (f"；{d.message}" if d.message else ""))
        if d.failed:
            print("  核验未通过：" + "；".join(sources.VERIFY_RULES[k] for k in d.failed))
        for s in d.skipped:
            print(f"  跳过：{s}")
    for s in r.skipped:
        print(f"清单跳过：{s}", file=sys.stderr)
    batches.record_cli("source_publish", args.as_user,
                       {"docs": len(r.docs), "published": sum(d.published for d in r.docs),
                        "manual": sum(d.manual for d in r.docs), "rejected": sum(d.rejected for d in r.docs),
                        "sampled": len(r.sampled), "suspended": bool(r.suspended)}, args.dir)
    if isinstance(getattr(args, "counts", None), dict):         # 采集回传导入（B41⑥）要入库数
        args.counts["stored"] = sum(d.published + d.manual + d.agent + d.unchanged for d in r.docs)  # 无变化的已在库里
    print(f"合计：自动发布 {sum(d.published for d in r.docs)}，交 Agent 补全 {sum(d.agent for d in r.docs)}，转人工 {sum(d.manual for d in r.docs)}；"
          f"抽检 {len(r.sampled)} 条（知识审批页“抽检”）"
          + (f"；已下线跳过 {n_ret} 条（条目已下线，不再修订）" if (n_ret := sum(d.retired for d in r.docs)) else ""))
    if reasons := r.manual_reasons():      # #1749：按原因计数，转人工的照旧先经依据原文程序初审
        print("转人工原因：" + "；".join(f"{sources.VERIFY_RULES[k]} {n} 份" for k, n in reasons.items()))
    if args.report:
        Path(args.report).write_text(json.dumps(r.to_json(), ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


def kb_draft(args: argparse.Namespace) -> int:
    from pathlib import Path

    from ..kb import batches, drafting

    src = Path(args.source)
    if not src.is_file():
        print(f"资料文件不存在：{src}", file=sys.stderr)
        return 1
    defaults = {k: v for k, v in (("product", args.product), ("domain", args.domain)) if v}
    with SessionLocal() as db:
        user = _knowledge_user(db, args.as_user)
        if user is None:
            return 1
        try:
            report = drafting.draft(db, user, src.name, src.read_bytes(), source_detail=args.source_detail,
                                    defaults=defaults)
        except drafting.DraftError as e:
            print(f"起草失败：{e}", file=sys.stderr)
            return 2
    written = drafting.write_report(report, Path(args.out))
    batches.record_cli("draft", args.as_user, {"accepted": len(report.accepted), "rejected": len(report.rejected),
                                               "pending": len(report.pending), "calls": report.calls}, args.source)
    print(f"调用模型 {report.calls} 次（{report.model}）。{report.note}")
    print(f"起草 {len(report.accepted)} 条，写到 {args.out}；退回 {len(report.rejected)} 条（见 {args.out}/_rejected/）")
    for p in written:
        todo = report.pending.get(p.name.removesuffix(".new.md").removesuffix(".md"))
        print(f"  {p.name}" + (f"  待核引用 {len(todo)} 处：{'、'.join(todo[:5])}" if todo else ""))
    if report.pending:
        print(f"{len(report.pending)} 条有待核引用（库里没有对应的依据原文）：先 kb-source-split 切条入库原文，或改正引用，否则不能提交审核。")
    print("这些只是草稿文件：专家逐条修改核对后，用 kb-import 导入，再经双人审核后发布。")
    return 0
