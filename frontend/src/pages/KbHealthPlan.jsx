import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, StatusChip } from "../components/kit.jsx";

// #1205（#1196 拆单）：知识健康页接上已做的两块后端——
// ① 六期 B50/B73 月度知识建设计划（/api/kb/health/month-plan、…/outcome、…/priority）：业务角色只读，
//    只有知识管理员能调优先级，须写一句理由；缺口只出编号，不含原文。
// ② 六期 B51 回流学习月度汇总（/api/kb/health/revision-monthly）：只出主题键与计数，候选在“我的任务”里认可。
const GAP_STATUS = { open: ["未完成", "warn"], done: ["已完成", "ok"], dropped: ["已撤下", "muted"] };
const GROUPS = { sections: "章节常被改", masters: "母版常被改", cards: "确认卡常被改", self_decided: "常选“我来定”" };
// #1730（总成 6.2 / 走查 C10）：“由谁”——人名（派了补齐卡）、平台在补或审核中；人工类排进本月自动派人出卡。
const WHO_TONE = { human: "warn", agent: "info", review: "muted" };
const hours = (m) => `${Math.round((m || 0) / 6) / 10} 小时`;

// #2444（v10 health 月度计划工作区）：明细上方按 域 · 层 汇总重点——格（不含撤下的）、目标（最晚一周截至前补齐 · 已完成）、
// 由谁（未完成条目的“由谁”去重）；只读同一份 items，不另取数。
export function planFocus(items, weeks) {
  const ends = Object.fromEntries((weeks || []).map((w) => [w.week, w.end]));
  const groups = new Map();
  for (const it of items || []) {
    if (it.status === "dropped") continue;
    const k = `${it.domain || "未归域"} · ${it.layer || "—"}`;
    const g = groups.get(k) || { focus: k, cells: 0, done: 0, week: 0, who: [] };
    g.cells += 1;
    g.done += it.status === "done";
    g.week = Math.max(g.week, it.week || 0);
    if (it.status === "open" && it.who && !g.who.includes(it.who)) g.who.push(it.who);
    groups.set(k, g);
  }
  return [...groups.values()].map((g) => {
    const end = ends[g.week];
    return { focus: g.focus, cells: g.cells, goal: `${end ? `${end.slice(5)} 前补齐` : "本月补齐"} · 已完成 ${g.done} / ${g.cells}`,
      who: g.who.join(" + ") || "—" };
  });
}

// #2455（v10 health 月度计划）：“计划 vs 实际累积”两条线 + 结论一句；只读同一份 weeks（累计计划 / 累计完成）
export function planConclusion(d) {
  const head = `本月计划补齐 ${d.target} 格`;
  const w = [...(d.weeks || [])].reverse().find((x) => x.done != null);
  if (!w) return `${head}，还没有完成记录。`;
  const cmp = w.done > w.planned ? "略快于计划" : w.done < w.planned ? "慢于计划" : "与计划持平";
  return `${head}，截至第 ${w.week} 周已补 ${w.done} 格，${cmp}（计划 ${w.planned} 格）。`;
}

export function PlanLine({ weeks, w = 560, h = 160 }) {
  const ws = weeks || [];
  const max = Math.max(1, ...ws.map((x) => Math.max(x.planned || 0, x.done || 0)));
  const x = (i) => +(30 + (ws.length > 1 ? (i / (ws.length - 1)) * (w - 50) : 0)).toFixed(1);
  const y = (v) => +(h - 24 - (v / max) * (h - 40)).toFixed(1);
  const line = (vals) => vals.map((v, i) => (v == null ? null : `${x(i)},${y(v)}`)).filter(Boolean).join(" ");
  const done = ws.map((p) => p.done ?? null);
  const label = `计划 vs 实际累积：计划 ${ws.map((p) => p.planned).join("、")}；实际 ${done.filter((v) => v != null).join("、") || "—"}`;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={label}>
      <line x1="30" y1={h - 24} x2={w - 20} y2={h - 24} stroke="var(--ln2)" />
      <polyline points={line(ws.map((p) => p.planned))} fill="none" stroke="var(--tx3)" strokeWidth="2" strokeDasharray="6 4" />
      <polyline points={line(done)} fill="none" stroke="var(--cyan)" strokeWidth="2.5" />
      {ws.map((p, i) => <text key={p.week} x={x(i)} y={h - 6} fill="var(--tx3)" fontSize="11" textAnchor="middle">第 {p.week} 周</text>)}
      <text x={w - 20} y="14" fill="var(--tx2)" fontSize="11" textAnchor="end">虚线 计划 · 实线 实际</text>
    </svg>
  );
}

export function prevMonth(month) {
  const [y, m] = month.split("-").map(Number);
  return m === 1 ? `${y - 1}-12` : `${y}-${String(m - 1).padStart(2, "0")}`;
}

function Adjust({ item, onDone }) {
  const [open, setOpen] = useState(false);
  const [rank, setRank] = useState("1");
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  if (!open) return <button type="button" className="u-btn" onClick={() => setOpen(true)}>调优先级</button>;
  const ok = Number(rank) >= 1 && reason.trim().length >= 2;
  async function save() {
    setBusy(true);
    setError("");
    try {
      await api.kbMonthPlanPriority(item.gap_id, Number(rank), reason.trim());
      setOpen(false);
      onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="row">
      <input className="inp" type="number" min={1} value={rank} onChange={(e) => setRank(e.target.value)} aria-label="排到第几位" />
      <input className="inp" maxLength={500} placeholder="理由（必填）" value={reason} onChange={(e) => setReason(e.target.value)}
        aria-label="调整理由" />
      <button type="button" className="u-btn pri" disabled={busy || !ok} onClick={save}>排入计划</button>
      <button type="button" className="u-btn" onClick={() => setOpen(false)}>取消</button>
      {error && <span className="err" role="alert">{error}</span>}
    </div>
  );
}

export function MonthPlan() {
  const [d, setD] = useState(null);
  const [last, setLast] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(async () => {
    setError(null);
    try {
      const plan = await api.kbMonthPlan();
      setD(plan);
      setLast(await api.kbMonthPlanOutcome(prevMonth(plan.month)));
    } catch (e) {
      setError(e);
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  if (error) return <Loading error={error} />;
  if (!d) return <Loading what="月度计划" />;
  return (
    <section className="pnl pad" aria-label="月度计划">
      <h2 className="h2">月度知识建设计划 · {d.month}</h2>
      {last?.plan && (
        <div className="sub">上月（{last.month}）完成 {last.done} / {last.target} 格（{last.progress}%），撤下 {last.dropped} 格</div>
      )}
      {!d.plan ? <EmptyState title="本月计划还没生成">每月初按缺口与专家产能自动排出，生成后在这里看进度。</EmptyState> : (
        <>
          <div className="row">
            <StatusChip tone="info">目标 {d.target} 格</StatusChip>
            <StatusChip tone="ok">已完成 {d.done}（{d.progress}%）</StatusChip>
            <StatusChip tone="warn">未完成 {d.open}</StatusChip>
            <span className="sub">剩余工作量 {hours(d.planned_minutes)} · 本月产能 {hours(d.capacity_minutes)} · 专家 {d.experts} 人 · 第 {d.revision} 版</span>
          </div>
          {d.weeks?.length > 0 && <PlanLine weeks={d.weeks} />}
          <div className="chartnote"><b>结论：</b>{planConclusion(d)}</div>
          {d.weeks?.length > 0 && (
            <div className="tbl-wrap">
              <table className="tbl" aria-label="按周累积">
                <thead><tr><th>周</th><th>截至</th><th>累计计划</th><th>累计完成</th></tr></thead>
                <tbody>
                  {d.weeks.map((w) => (
                    <tr key={w.week}><td>第 {w.week} 周</td><td>{w.end}</td><td>{w.planned}</td><td>{w.done ?? "—"}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {d.items.length > 0 && (
            <div className="tbl-wrap">
              <table className="tbl" aria-label="按重点汇总">
                <thead><tr><th>重点</th><th>格</th><th>目标</th><th>由谁</th></tr></thead>
                <tbody>
                  {planFocus(d.items, d.weeks).map((r) => (
                    <tr key={r.focus}><td>{r.focus}</td><td>{r.cells}</td><td>{r.goal}</td><td>{r.who}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="tbl-wrap">
            <table className="tbl" aria-label="计划条目">
              <thead><tr><th>缺口编号</th><th>分档</th><th>层</th><th>排在</th><th>工作量</th><th>由谁</th><th>状态</th>{d.can_adjust && <th>调整</th>}</tr></thead>
              <tbody>
                {d.items.map((it) => {
                  const [label, tone] = GAP_STATUS[it.status] || [it.status, "muted"];
                  return (
                    <tr key={it.gap_id}>
                      <td className="mono">{it.key || it.gap_id}{it.pinned && <span className="u-chip c-c">已置顶</span>}</td>
                      <td>{it.tier}</td>
                      <td>{it.layer || "—"}</td>
                      <td>{it.week ? `第 ${it.week} 周` : "—"}</td>
                      <td>{hours(it.minutes)}</td>
                      <td>{it.who ? <StatusChip tone={WHO_TONE[it.who_kind] || "muted"}>{it.who}</StatusChip> : "—"}</td>
                      <td><StatusChip tone={tone}>{label}</StatusChip></td>
                      {d.can_adjust && <td>{it.status === "open" && <Adjust item={it} onDone={load} />}</td>}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {d.next?.length > 0 && <div className="sub">下月候补 {d.next_count} 格：{d.next.map((it) => it.key || it.gap_id).join("、")}</div>}
        </>
      )}
    </section>
  );
}

export function RevisionMonthly() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { Promise.resolve().then(() => api.kbRevisionMonthly()).then(setD, setError); }, []);
  if (error) return <Loading error={error} />;
  if (!d) return <Loading what="回流学习汇总" />;
  const s = d.summary || {};
  const cal = s.calibration || {};
  const any = Object.keys(GROUPS).some((g) => (s[g] || []).length);
  return (
    <section className="pnl pad" aria-label="回流学习月度汇总">
      <h2 className="h2">回流学习 · 近一个月</h2>
      <div className="sub">顾问改动 Agent 产出的规律，只出主题与计数；候选知识在“我的任务”里由知识专家认可。</div>
      {cal.judged > 0 && <div className="sub">签署校准：判过 {cal.judged} 章，一致率 {cal.rate ?? "—"}%</div>}
      {!any ? <EmptyState title="近一个月没有反复出现的改动">改动跨项目重复出现时才会汇总到这里。</EmptyState> : (
        <div className="tbl-wrap">
          <table className="tbl" aria-label="改动主题">
            <thead><tr><th>类别</th><th>主题</th><th>项目数</th><th>次数</th></tr></thead>
            <tbody>
              {Object.entries(GROUPS).flatMap(([g, label]) => (s[g] || []).map((r) => (
                <tr key={`${g}-${r.topic}`}><td>{label}</td><td className="mono">{r.topic}</td><td>{r.projects}</td><td>{r.count}</td></tr>
              )))}
            </tbody>
          </table>
        </div>
      )}
      {d.history?.length > 0 && (
        <div className="sub">往月：{d.history.map((h) => `${h.month} 新候选 ${h.candidates} 条`).join("；")}</div>
      )}
    </section>
  );
}
