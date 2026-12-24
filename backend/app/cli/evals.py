"""运维命令行 · 评测：Agent 评测、依据查询评测、组装评测、关口汇总。"""
from __future__ import annotations

import argparse
import json
import os
import sys

from sqlalchemy import select

from ..core.config import get_settings
from ..core.db import SessionLocal
from ..models import User


def agent_eval_lint(args: argparse.Namespace) -> int:
    from pathlib import Path

    from ..agents import evalgate

    n, issues, extras = evalgate.run(Path(args.path), [Path(d) for d in args.entries or []])
    for i in issues:
        print(f"  {i}")
    print(f"评测门：{n} 个文件，问题 {len(issues)} 处；扩展：{'、'.join(extras) or '无（A24 未接入）'}")
    print("评测门通过" if n and not issues else "评测门未通过")
    return 0 if n and not issues else 1


def agent_eval_majority(args: argparse.Namespace) -> int:
    from pathlib import Path

    from ..agents import evalgate

    ok, lines = evalgate.majority([json.loads(Path(f).read_text(encoding="utf-8")) for f in args.reports])
    for line in lines:
        print(line)
    print(f"{len(args.reports)} 轮多数判定：{'通过' if ok else '未通过'}")
    return 0 if ok else 1


def eval_gate_summary(args: argparse.Namespace) -> int:
    from pathlib import Path

    from ..core.db import SessionLocal
    from ..services import eval_gate

    path = Path(args.file) if args.file else eval_gate.summary_path()
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
        print(f"摘要文件：{path}")
    else:
        with SessionLocal() as db:
            recent = eval_gate._verdicts(db, 1)
        if not recent:
            print(f"没有回归评测结论（摘要文件 {path} 不存在，审计里也没有）")
            return 0
        data = recent[0]
        print(f"摘要文件 {path} 不存在，以下读最近一次审计 {eval_gate.ACTION}")
    for line in eval_gate.format_summary(data):
        print(line)
    return 0


def eval_gate_run(args: argparse.Namespace) -> int:
    from ..core.db import SessionLocal
    from ..services import eval_gate

    with SessionLocal() as db:
        job, note = eval_gate.enqueue_manual(db, "cli")
    print(note)
    return 0 if job else 1


def agent_eval(args: argparse.Namespace) -> int:
    from pathlib import Path

    from ..agents import evalset

    paths = sorted(Path(args.path).glob("*.yaml")) if Path(args.path).is_dir() else [Path(args.path)]
    try:
        cases = evalset.validate([c for p in paths for c in evalset.load(p)])
    except evalset.EvalError as e:
        print(f"评测集有问题：{e}", file=sys.stderr)
        return 1
    if args.product:
        cases = [c for c in cases if c.get("product", "") == args.product]
    if args.agent:
        cases = [c for c in cases if c["agent"] == args.agent]
    if not cases:
        print("没有符合条件的题目", file=sys.stderr)
        return 1
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == args.as_user))
        if user is None or not user.is_active:
            print(f"用户 {args.as_user} 不存在或已停用", file=sys.stderr)
            return 1
        answers = None
        if args.answers:
            if get_settings().is_prod:
                print("生产环境不写答案原文（--answers 只用于开发、测试环境回放虚拟题目）", file=sys.stderr)
            else:
                answers = Path(args.answers)
                answers.mkdir(parents=True, exist_ok=True)
        total = len(cases)
        done = [0]

        def progress(r: evalset.CaseResult, secs: float, text: str) -> None:
            done[0] += 1
            mark = "通过" if r.passed else {"demo": "跳过", "error": "出错", "blocked": "拦截"}.get(r.status, "未通过")
            why = f"：{'；'.join(r.reasons)}" if r.reasons else ""
            print(f"[{done[0]}/{total}] {r.id} {mark} {secs:.0f} 秒{why}", flush=True)
            if answers is not None and text:
                (answers / f"{r.id}.md").write_text(text, encoding="utf-8")

        rep = evalset.run(db, user, cases, timeout=args.case_timeout, on_result=progress)
    print(evalset.format_report(rep, snippets=not get_settings().is_prod), flush=True)   # 命中片段只在非生产（#1945）
    if args.out:
        Path(args.out).write_text(json.dumps(rep.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"明细已写到 {args.out}（只有题号、计数和未通过原因，不含答案原文）")
    if answers is not None:
        print(f"答案原文已逐题写到 {answers}（{len(rep.answers)} 份，虚拟题目回放用，不要提交或外传）")
    return 0 if rep.passed else 3


def kb_assembly_eval(args: argparse.Namespace) -> int:
    from pathlib import Path

    from ..kb import assembly_eval as ae
    from ..kb import search

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == args.as_user))
        if user is None or not user.is_active:
            print(f"用户 {args.as_user} 不存在或已停用", file=sys.stderr)
            return 1
        try:
            if args.gate:
                ok, line, base, report = ae.gate(db, user, ae.load(Path(args.evalset)))
                print(ae.format_report(base))
                print()
                print(ae.format_report(report))
                print(line)
                if args.out:
                    Path(args.out).write_text(json.dumps(report.to_json(), ensure_ascii=False, indent=2),
                                              encoding="utf-8")
                return 0 if ok else 3
            report = ae.run(db, user, ae.load(Path(args.evalset)), strategy=args.strategy)
            verdict = None
            if args.baseline:
                base = json.loads(Path(args.baseline).read_text(encoding="utf-8"))
                verdict = ae.compare(report, base, min_gain=args.min_gain)
        except (ae.AssemblyEvalError, search.SearchError, OSError, ValueError) as e:
            print(f"装配评测没有完成：{e}", file=sys.stderr)
            return 1
    print(ae.format_report(report))
    if args.out:
        Path(args.out).write_text(json.dumps(report.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"明细已写到 {args.out}（只有章节编号、知识 key 和计数，不含正文）")
    if verdict is not None:
        print(verdict[1])
        return 0 if verdict[0] else 3
    return 0


def kb_eval(args: argparse.Namespace) -> int:
    from pathlib import Path

    from ..kb import batches, embed_compare, evaluate
    from ..services import gateway

    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.username == args.as_user))
        if user is None or not user.is_active:
            print(f"用户 {args.as_user} 不存在或已停用", file=sys.stderr)
            return 1
        try:
            questions = evaluate.load_questions(Path(args.questions))
            if args.embed_compare:
                emb = embed_compare.run(db, user, questions, b_url=args.b_url, b_model=args.b_model,
                                        b_dim=args.b_dim, b_key=os.environ.get("EMBED_B_API_KEY", ""))
            elif args.sweep:
                from ..kb import sweep

                swp = sweep.run(db, user, questions)
            elif args.compare:
                from ..kb import compare

                cmp = compare.run(db, user, questions)
            else:
                report = evaluate.run(db, user, questions, include_candidates=args.with_candidates)
        except (evaluate.EvalError, ValueError) as e:
            print(f"题目文件有问题：{e}", file=sys.stderr)
            return 1
        except (embed_compare.EmbedCompareError, gateway.GatewayError, gateway.BlockedError) as e:
            print(f"向量模型对比没有完成：{e}", file=sys.stderr)
            return 1
    if args.embed_compare:
        print(embed_compare.format_report(emb))
        if args.out:
            Path(args.out).write_text(json.dumps(emb.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"明细已写到 {args.out}（只有题号、名次和指标）")
        return 0
    if args.sweep:
        print(sweep.format_report(swp))
        if args.out:
            Path(args.out).write_text(json.dumps(swp.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"明细已写到 {args.out}（只有门槛、计数和准确率）")
        return 0
    if args.compare:
        batches.record_cli("eval", args.as_user, {"total": cmp.total, "compare": True, "passed": cmp.passed,
                                                  "demo": cmp.demo, "accuracy_with_kb": cmp.with_kb.get("accuracy"),
                                                  "accuracy_no_kb": cmp.no_kb.get("accuracy")}, args.questions)
        print(compare.format_report(cmp))
        if args.out:
            Path(args.out).write_text(json.dumps(cmp.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"明细已写到 {args.out}（含题号和识别出的引用，不含答案原文）")
        return 0 if cmp.passed else 3
    batches.record_cli("eval", args.as_user, {"total": report.total, "compare": False,
                                              "accuracy": round(report.accuracy, 4),
                                              "passed": report.accuracy >= 0.9}, args.questions)
    print(evaluate.format_report(report))
    if args.out:
        Path(args.out).write_text(json.dumps(report.to_json(), ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"明细已写到 {args.out}")
    return 0 if report.accuracy >= 0.9 else 3
