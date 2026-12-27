"""运维命令行 · 运维：保留期、删除、存储、审计、用量、任务、自检、配置校验、分库与重向量化。"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

from sqlalchemy import select

from ..core import audit
from ..core.config import get_settings
from ..core.db import SessionLocal
from ..models import Project


def retention_report(args: argparse.Namespace) -> int:
    from ..project import retention
    names = {retention.ACTIVE: "未验收", retention.RETAINED: "保留中", retention.DUE_SOON: "即将到期",
             retention.DUE: "已到期"}
    with SessionLocal() as db:
        rows = [(p, retention.status(p)) for p in db.scalars(select(Project).order_by(Project.deletion_due_on,
                                                                                         Project.code))]
    rows = [(p, st) for p, st in rows if args.all or st.state != retention.ACTIVE]
    if not rows:
        print("没有已验收的项目")
        return 0
    for p, st in rows:
        due = p.deletion_due_on.isoformat() if p.deletion_due_on else "-"
        acc = p.accepted_on.isoformat() if p.accepted_on else "-"
        left = f"{st.days_left} 天" if st.days_left is not None else "-"
        state = "已删除" if p.deleted_at is not None else names[st.state]
        print(f"{p.code:<12} {p.tier:<8} 验收 {acc}  保留 {p.retention_months} 个月  到期 {due}  "
              f"剩余 {left:<8} {state}")
    return 0


def deletion_scan(args: argparse.Namespace) -> int:
    """立即执行一次到期扫描（worker 每小时自动执行），为已到期的项目发起删除申请。"""
    from ..project import deletion
    with SessionLocal() as db:
        made = deletion.scan_due(db)
        print(f"发起到期删除申请 {len(made)} 个" + ("：" + "、".join(d.project.code for d in made) if made else ""))
    return 0


def deletion_report(args: argparse.Namespace) -> int:
    """删除申请与删除记录（只有代号、日期、计数和回流情况）。"""
    from ..project import deletion
    names = {"pending": "待确认", "confirmed": "删除中", "done": "已删除", "cancelled": "已撤销"}
    if args.monthly:
        from ..services import ops
        with SessionLocal() as db:
            months = ops.monthly_deletions(db)
        if not months:
            print("没有删除申请")
        for m in months:
            print(f"{m['month']}  发起 {m['requested']:>3}  已删除 {m['done']:>3}（按期 {m['on_time']}）  "
                  f"撤销 {m['cancelled']:>3}  未完成 {m['open']:>3}（逾期 {m['overdue']}）")
        return 0
    with SessionLocal() as db:
        rows = db.scalars(select(deletion.ProjectDeletion).order_by(deletion.ProjectDeletion.id)).all()
        if not args.all:
            rows = [d for d in rows if d.status in deletion.OPEN]
        if not rows:
            print("没有删除申请" if args.all else "没有未完成的删除申请（--all 含已完成）")
            return 0
        for d in rows:
            done = d.completed_at.date().isoformat() if d.completed_at else "-"
            print(f"#{d.id:<4} {d.project.code:<12} {deletion.KIND_NAMES[d.kind]:<12} {names[d.status]:<4} "
                  f"应完成 {d.due_by.isoformat()}  确认 {d.confirmed_by or '-'}  完成 {done}  "
                  f"回流 {deletion.FLOWBACK.get(d.flowback, '-')}")
    return 0


def storage_provision(args: argparse.Namespace) -> int:
    """三期 G1 最小权限：运维用对象存储根账号建桶、加密、建应用账号、挂只限两个桶的策略（可重复执行）。
    根账号口令只从本次命令的环境变量 MINIO_ROOT_PASSWORD 读，不写进平台配置；审计不记口令。"""
    from ..services import storage

    s = get_settings()
    root_user, root_password = os.environ.get("MINIO_ROOT_USER", ""), os.environ.get("MINIO_ROOT_PASSWORD", "")
    if not s.minio_endpoint or not root_user or not root_password:
        print("要配置 MINIO_ENDPOINT，并在本次命令的环境变量里给出 MINIO_ROOT_USER、MINIO_ROOT_PASSWORD"
              "（docker compose run --rm -e MINIO_ROOT_PASSWORD=... backend python -m app.cli storage-provision）",
              file=sys.stderr)
        return 1
    try:
        r = storage.provision(root_user, s.minio_access_key, s.minio_secret_key, root_password=root_password)
    except storage.StorageError as e:
        print(str(e), file=sys.stderr)
        return 1
    with SessionLocal() as db:
        audit.record(db, actor="cli", action="storage.provision", result="allowed", account=r.account,
                     policy=r.policy, created_buckets=len(r.created_buckets))
    print(f"应用账号 {r.account} 已挂策略 {r.policy}；新建桶 {', '.join(r.created_buckets) or '无'}")
    return 0


def indicators_cmd(args: argparse.Namespace) -> int:
    """指标看板（三期 F2①）；--v4 只出 v4.0 验收口径一页汇总（四期 F2③）。只有数字，不出项目代号和正文。"""
    from datetime import datetime, timedelta, timezone

    from ..services import indicators, indicators_v4

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=args.days)
    with SessionLocal() as db:
        if args.v4:
            print(indicators_v4.render(indicators_v4.summary(db, start, end)))
        else:
            print(json.dumps(indicators.compute(db, start, end), ensure_ascii=False, indent=2))
    return 0


def _head_hash(v: str) -> str:
    if v and not re.fullmatch(r"[0-9a-f]{64}", v):
        raise argparse.ArgumentTypeError("--head-hash 须为 64 位十六进制")
    return v


def backup_record(args: argparse.Namespace) -> int:
    """备份、恢复脚本（scripts/backup.sh、restore.sh）完成后记一条审计：只有时间戳、链头编号和字节数。"""
    if not re.fullmatch(r"\d{8}T\d{6}Z", args.stamp):
        print("--stamp 格式为 20270110T020000Z", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        extra = {"head_hash": args.head_hash} if args.head_hash else {}     # 审计页“备份链头”下拉用（六期 A152）
        audit.record(db, actor="cli", action=f"backup.{args.op}", result="allowed", stamp=args.stamp,
                     head_id=args.head_id, bytes=args.bytes, **extra)
    print(f"已记录 backup.{args.op} {args.stamp}")
    return 0


KB_SYNC_ACTIONS = {"ok": ("kb.sync.ok", "allowed"), "realign": ("kb.sync.realign", "allowed"),
                   "fail": ("kb.sync.fail", "error")}


def _git_hash(v: str) -> str:
    if v and not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", v):
        raise argparse.ArgumentTypeError("须为 git 提交哈希（40 或 64 位十六进制）")
    return v


def kb_sync_record(args: argparse.Namespace) -> int:
    """#1856：scripts/kb_acquire_sync.sh 资料仓同步出问题 / 自动对齐 / 恢复时记一条审计，指标与告警由此而来。
    只记状态、阶段、数量、提交哈希和另存目录名（时间 + 哈希前缀），不记文件名和内容。"""
    if args.saved and not re.fullmatch(r"\d{8}T\d{6}Z-[0-9a-f]{1,12}", args.saved):
        print("--saved 格式为 20261220T000000Z-<哈希前 12 位>", file=sys.stderr)
        return 1
    if args.batch and not re.fullmatch(r"[0-9A-Za-z._-]{1,64}", args.batch):
        print("--batch 只能是回传批次号（字母、数字、.-_，≤64 字）", file=sys.stderr)
        return 1
    action, result = KB_SYNC_ACTIONS[args.state]
    detail = {k: getattr(args, k) for k in ("stage", "ahead", "behind", "dirty", "head", "upstream", "saved", "batch")
              if getattr(args, k)}
    with SessionLocal() as db:
        audit.record(db, actor="platform", action=action, result=result, **detail)
        if args.stage == "import" and args.batch and args.state in ("fail", "ok"):   # #2099：连败暂停推报警卡，成功关卡
            from ..kb import gap_loop
            gap_loop.return_stuck(db, args.batch, ok=args.state == "ok")
    print(f"已记录 {action}")
    return 0


def kb_snapshot_record(args: argparse.Namespace) -> int:
    """#2095：scripts/kb_snapshot.sh 每次快照成功 / 失败记一条审计，指标与告警由此而来。只记状态、阶段和条数。"""
    ok = args.state == "ok"
    detail = {"count": args.count} if ok else {"stage": args.stage}
    with SessionLocal() as db:
        audit.record(db, actor="platform", action=f"kb.snapshot.{args.state}", result="allowed" if ok else "error",
                     **detail)
    print(f"已记录 kb.snapshot.{args.state}")
    return 0


def kb_snapshot_last_ok(args: argparse.Namespace) -> int:
    """#2181：打印最近一次 kb.snapshot.ok 的 Unix 秒数（从没成功过为 0），给 scripts/kb_snapshot.sh --check 判断是否停摆。"""
    from ..services import ops
    with SessionLocal() as db:
        ok = ops.kb_snapshot_last(db)["ok"]
    print(int(ok.timestamp()) if ok else 0)
    return 0


def verify_audit(args: argparse.Namespace) -> int:
    with SessionLocal() as db:
        r = audit.verify_chain(db, args.expect_head)
        audit.record(db, actor="cli", action=audit.VERIFY_ACTION, result="allowed" if r.ok else "error",
                     checked=r.checked, head_id=r.head_id, error_id=r.error_id)
    print(f"结果：{'完整' if r.ok else '发现问题'}")
    print(f"链上记录：{r.checked} 条；链前旧记录：{r.legacy} 条")
    print(f"链头：id={r.head_id}  hash={r.head_hash}")
    if not r.ok:
        print(f"问题：{r.error}" + (f"（id={r.error_id}）" if r.error_id else ""))
    return 0 if r.ok else 2


def quality_fp_stats(args: argparse.Namespace) -> int:  # noqa: ARG001
    """四期 A18②：各类阻断的驳回率（误报率）和是否已自动降为提醒。"""
    from ..project import contradictions

    with SessionLocal() as db:
        rows = contradictions.false_positive_stats(db)
    print(f"阻断误报率（样本不少于 {contradictions.CALIBRATE_MIN} 条且驳回率不低于 "
          f"{contradictions.CALIBRATE_RATE:.0%} 的类别自动降为提醒；机密与客户信息、资质用语不降）：")
    for r in rows:
        mark = "已降为提醒" if r["calibrated"] else ""
        print(f"{r['by']:<6} {r['category']:<10} 阻断 {r['total']:>5}  驳回 {r['waived']:>5}  驳回率 {r['rate']:.1%}  {mark}")
    return 0


def usage_report(args: argparse.Namespace) -> int:
    from ..services import usage

    group = tuple(g.strip() for g in args.by.split(",") if g.strip())
    if not group or set(group) - {"username", "project_code", "model"}:
        print("--by 只能是 username、project_code、model 的组合", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        rows = usage.summary(db, args.days, group)
    print(f"最近 {args.days} 天大模型用量（按 {'、'.join(group)}）：")
    for r in rows:
        keys = "  ".join(f"{r[g] or '-':<16}" for g in group)
        print(f"{keys}  调用 {r['calls']:>5}  输入 {r['prompt_tokens']:>9}  输出 {r['completion_tokens']:>9}  "
              f"失败 {r['errors']:>3}  拦截 {r['blocked']:>3}")
    return 0


def catalog_check(args: argparse.Namespace) -> int:
    """校验 products/、modules/ 下的服务产品与模块配置（二期 A1，docs/接口约定.md）。"""
    from ..products import config

    cat = config.load()
    for prod in cat.products.values():
        print(f"产品 {prod.code} {prod.name}（{prod.status}，版本 {prod.version}）：交付件 {len(prod.deliverables)} 个、"
              f"交付链 {len(prod.chain)} 步、门禁 {len(prod.gates)} 条")
    for mod in cat.modules.values():
        print(f"模块 {mod.code} {mod.name}（{mod.status}，版本 {mod.version}）：可挂 {'、'.join(mod.products)}")
    for problem in cat.problems:
        print(f"问题：{problem}", file=sys.stderr)
    print(f"共 {len(cat.products)} 个产品、{len(cat.modules)} 个模块、{len(cat.problems)} 个问题")
    return 1 if cat.problems else 0


def product_check(args: argparse.Namespace) -> int:
    """六期 A19 就绪自检：逐项列出产品还缺什么（docs/产品工厂范围稿.md 3.1）；必需项不通过退出码 1。"""
    from ..products import config, readiness

    cat = config.load()
    code = (args.code or "").strip().upper()
    if code and code not in cat.products:
        print(f"没有产品 {code}（products/*.yaml 里找不到，先跑 catalog-check）", file=sys.stderr)
        return 1
    bad = 0
    for prod in [cat.products[code]] if code else list(cat.products.values()):
        items = readiness.check(prod, problems=cat.problems)
        s = readiness.summary(items)
        print(f"产品 {prod.code} {prod.name}（{prod.status}）：就绪 {s['passed']}/{s['total']}，"
              + ("必需项全部通过" if s["required_ok"] else "必需项未通过"))
        for i in items:
            if not i.ok:
                print(f"  缺 [{i.level}] {i.name}：" + "；".join(i.missing))
        bad += not s["required_ok"]
    return 1 if bad else 0


def product_new(args: argparse.Namespace) -> int:
    """六期 A19 脚手架：生成 draft 产品骨架与占位文件，紧接着跑就绪自检列待补（docs/产品工厂范围稿.md 3.2）。"""
    from ..products import config, scaffold

    code = (args.code or "").strip().upper()
    base = config.catalog_dir()
    try:
        written = scaffold.new(code, name=args.name, domain=args.domain, base=base)
    except ValueError as e:
        print(f"未生成：{e}", file=sys.stderr)
        return 1
    print(f"已生成产品 {code} 骨架（status: draft，不出现在立项弹窗）：")
    for path in written:
        print(f"  {path.relative_to(base).as_posix()}")
    print("需要手工补（脚手架不自动改）：")
    for i, m in enumerate(scaffold.manual(code), 1):
        print(f"  {i}. {m}")
    cat = config.load(base)
    mine = [x for x in cat.problems if x.startswith(f"{code.lower()}.yaml")]
    for x in mine:
        print(f"  配置问题：{x}", file=sys.stderr)
    product_check(argparse.Namespace(code=code))
    return 1 if mine else 0


def jobs_status(args: argparse.Namespace) -> int:
    from ..models import Job
    from ..services import jobs

    with SessionLocal() as db:
        summary = jobs.summary(db)
        failed = db.scalars(select(Job).where(Job.status == "failed").order_by(Job.id.desc()).limit(10)).all()
    print("后台任务（种类：状态 数量）：")
    for kind, counts in sorted(summary.items()):
        print(f"  {kind}：" + "  ".join(f"{k} {v}" for k, v in sorted(counts.items())))
    if not summary:
        print("  （暂无任务）")
    for j in failed:
        print(f"  失败 #{j.id} {j.kind} 尝试 {j.attempts} 次：{j.last_error}")
    return 0


def jobs_dedup(args: argparse.Namespace) -> int:
    """#2110：某种类每个对象（payload 里的 --key）只留一条排队中的任务，其余取消并审计；只改 jobs 表状态。"""
    from ..services import jobs

    with SessionLocal() as db:
        r = jobs.dedup_queued(db, args.kind, args.key, actor="cli", dry_run=args.dry_run)
    print(f"{args.kind} 按 {args.key} 去重：保留排队 {r['kept']} 条，" + ("会取消" if args.dry_run else "已取消")
          + f"重复 {r['cancelled']} 条" + ("（dry-run，未改动）" if args.dry_run else ""))
    return 0


def jobs_cancel(args: argparse.Namespace) -> int:
    """#2142：取消单个排队中或执行中的任务（判失败 Cancelled 并审计 job.cancel），只改任务状态，不用重启 worker。"""
    from ..services import jobs

    with SessionLocal() as db:
        job = jobs.cancel(db, args.id, actor="cli")
    if job is None:
        print(f"任务 #{args.id} 不存在或已结束，未改动")
        return 1
    print(f"任务 #{job.id}（{job.kind}）已取消，槽位要等卡住的 worker 线程超时或重启 worker 才释放")
    return 0


def jobs_stuck(args: argparse.Namespace) -> int:
    """#2142：running 超过 --minutes 分钟（长任务、限时任务按各自时限放宽）的任务，有则打印告警并返回 1 供看门狗告警。"""
    from ..core.db import aware, utcnow
    from ..services import jobs

    with SessionLocal() as db:
        rows = jobs.stuck(db, args.minutes)
        now = utcnow()
        for j in rows:
            mins = int((now - aware(j.started_at)).total_seconds() // 60)
            print(f"告警：任务 #{j.id} {j.kind} 已运行 {mins} 分钟（worker {j.worker}），"
                  f"可用 python -m app.cli jobs-cancel {j.id} 取消")
    if not rows:
        print(f"没有运行超过 {args.minutes} 分钟的任务")
    return 1 if rows else 0


def selfcheck(args: argparse.Namespace) -> int:
    import time

    from ..models import Job
    from ..services import jobs

    with SessionLocal() as db:
        job_id = jobs.enqueue(db, "system.selfcheck", created_by="cli", max_attempts=1)
    print(f"已排自检任务 #{job_id}，等待 worker 执行（最多 {args.wait} 秒）……")
    deadline = time.time() + args.wait
    while time.time() < deadline:
        with SessionLocal() as db:
            job = db.get(Job, job_id)
            if job.status in ("done", "failed"):
                print(f"任务 #{job_id}：{job.status}" + (f"（{job.last_error}）" if job.last_error else ""))
                return 0 if job.status == "done" else 2
        time.sleep(1)
    print("超时：worker 没有执行，检查 docker compose ps 和 docker compose logs worker", file=sys.stderr)
    return 3


def kb_split(args: argparse.Namespace) -> int:
    from ..core import kb_split as ks
    from ..core.db import engine, kb_engine

    try:
        r = ks.split(engine, kb_engine, drop_source=args.drop_source)
    except ks.SplitError as e:
        print(str(e), file=sys.stderr)
        return 1
    with SessionLocal() as db:
        audit.record(db, actor="cli", action="kb.split", result="allowed",
                     rows=r.counts, copied=r.copied, dropped=r.dropped)
    for t, n in r.counts.items():
        print(f"{t}	{n}")
    print(("已复制并核对一致" if r.copied else "两边行数一致") + ("，主库里的知识区表已删除" if r.dropped else
          "；主库里的旧副本保留，确认无误后加 --drop-source 删除"))
    return 0


def kb_reembed(args: argparse.Namespace) -> int:
    from ..kb import search

    with SessionLocal() as db:
        n = search.reembed_all(db, created_by="cli")
    if not n:
        print("没有排任务：向量服务未配置（EMBED_BASE_URL），或数据库不是 PostgreSQL，或没有已发布条目")
        return 1
    print(f"已为 {n} 个已发布版本排向量化任务，由 worker 执行；进度用 python -m app.cli jobs 查看")
    return 0
