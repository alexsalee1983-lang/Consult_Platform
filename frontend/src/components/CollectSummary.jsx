// 六期 工序 v2 E4（issue 1505）：现场调研 › 回收与汇总（总成 5.15.2～5.15.4；演示 v10 p59-onsite 回收页签）。
// hero = 四类回收进度环 + 累积到货曲线（左）+ 投放区（右，调用方传入，复用统一导入面板）；下方页签满宽：台账 / 问卷汇总 / 访谈汇总 / 观察汇总 / 追问清单；
// 底部“回收完成”关口逐条列满足与否和差什么。数据只取 GET /collect/summary、/collect/digests（唯一数据源，2.12）；
// 三类汇总程序拼装、审阅分级“免”、只读，异常（矛盾、未答）才标出来。图形用 SVG 属性，颜色只用 theme.css 令牌。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { LoadFail, Loading } from "./common.jsx";
import { EmptyState, StatusChip } from "./kit.jsx";

export const COLLECT_SUBS = [["ledger", "台账"], ["survey", "问卷汇总"], ["interview", "访谈汇总"], ["observe", "观察汇总"], ["asks", "追问清单"]];
const MAX_SCORE = 5;   // 问卷自评满分 5（与后端 collect_summary.score 一致）

function useLoad(fn, deps) {
  const [d, setD] = useState(null);
  const [bad, setBad] = useState(false);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const load = useCallback(() => { setBad(false); fn().then(setD).catch(() => setBad(true)); }, deps);
  useEffect(load, [load]);
  return [d, bad, load];
}

export function useCollectSummary(code) {
  return useLoad(() => api.collect.summary(code), [code]);
}

// 单个进度环：done / total，收齐为绿、未齐为青
export function Ring({ ring }) {
  const r = 24, c = 2 * Math.PI * r;
  const ratio = ring.total ? Math.min(1, ring.done / ring.total) : 0;
  const full = ring.total > 0 && ring.done >= ring.total;
  return (
    <div className="row g4" aria-label={`${ring.name}回收`}>
      <svg width="60" height="60" viewBox="0 0 60 60" role="img" aria-label={`${ring.name} ${ring.done}/${ring.total}`}>
        <circle cx="30" cy="30" r={r} fill="none" stroke="var(--s3)" strokeWidth="6" />
        <circle cx="30" cy="30" r={r} fill="none" stroke={full ? "var(--ok)" : "var(--cyan)"} strokeWidth="6"
          strokeDasharray={`${(ratio * c).toFixed(2)} ${c.toFixed(2)}`} transform="rotate(-90 30 30)" />
        <text x="30" y="34" textAnchor="middle" fontSize="12" fill="var(--tx)">{Math.round(ratio * 100)}%</text>
      </svg>
      <div><div className="cap">{ring.name}</div><b className="mono">{ring.done}/{ring.total}</b></div>
    </div>
  );
}

// 累积到货曲线：按日累计四类到货合计；末点即四环已到之和（与台账同一口径）
export function curvePoints(curve, w = 440, h = 160, pad = 12) {
  const n = curve.length;
  const max = Math.max(1, ...curve.map((p) => p.total));
  return curve.map((p, i) => ({
    x: n === 1 ? w / 2 : pad + (i * (w - 2 * pad)) / (n - 1),
    y: h - pad - (p.total / max) * (h - 2 * pad), day: p.day, total: p.total,
  }));
}

export function Curve({ curve }) {
  if (!curve.length) return <div className="sub" aria-label="累积到货曲线">还没有到货。</div>;
  const pts = curvePoints(curve);
  const last = curve[curve.length - 1];
  return (
    <div aria-label="累积到货曲线">
      <div className="sb"><span className="cap">累积到货曲线</span><span className="sub">截至 {last.day.slice(5)} 累计 <b className="mono">{last.total}</b></span></div>
      <svg viewBox="0 0 440 160" width="100%" height="160" role="img" aria-label="按日累计到货">
        <line x1="12" y1="148" x2="428" y2="148" stroke="var(--ln)" />
        <polyline fill="none" stroke="var(--cyan)" strokeWidth="2" points={pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ")} />
        {pts.map((p) => <circle key={p.day} cx={p.x} cy={p.y} r="3" fill="var(--cyan)"><title>{`${p.day} 累计 ${p.total}`}</title></circle>)}
        <text x="12" y="158" fontSize="10" fill="var(--tx3)">{curve[0].day.slice(5)}</text>
        <text x="428" y="158" fontSize="10" textAnchor="end" fill="var(--tx3)">{last.day.slice(5)}</text>
      </svg>
    </div>
  );
}

export function CollectHero({ sum, drop }) {
  return (
    <section className="pnl pad mb8 grid2" aria-label="回收进度">
      <div>
        <div className="row g14 wrap mb8" aria-label="回收进度环">{sum.rings.map((r) => <Ring key={r.key} ring={r} />)}</div>
        <Curve curve={sum.curve} />
      </div>
      <div aria-label="投放区">{drop}</div>
    </section>
  );
}

export function CollectGate({ gate }) {
  return (
    <section className="pnl pad mt8" aria-label="回收完成关口">
      <div className="sb mb8"><b>调研 → 分析：{gate.name}</b>
        {gate.ok ? <StatusChip tone="ok">已满足</StatusChip> : <StatusChip tone="warn">未满足 {gate.conditions.filter((c) => !c.ok).length} 条</StatusChip>}</div>
      <ul className="lst">
        {gate.conditions.map((c) => (
          <li key={c.key} className="sb" aria-label={`关口条件 ${c.label}`}>
            <span>{c.label}{!c.ok && c.missing.length > 0 && <span className="sub"> · {c.missing.join("；")}</span>}</span>
            {c.ok ? <StatusChip tone="ok">满足</StatusChip> : <StatusChip tone="warn">未满足</StatusChip>}
          </li>
        ))}
      </ul>
    </section>
  );
}

// 问卷汇总雷达：每个控制项一轴，值 = 平均自评 / 满分
export function radarPoints(rows, cx = 110, cy = 100, rad = 80) {
  const n = rows.length;
  return rows.map((r, i) => {
    const a = (i * 2 * Math.PI) / n - Math.PI / 2, k = Math.min(1, r.avg / MAX_SCORE);
    return { x: cx + Math.cos(a) * rad * k, y: cy + Math.sin(a) * rad * k, ax: cx + Math.cos(a) * rad, ay: cy + Math.sin(a) * rad, label: r.control };
  });
}

function Radar({ rows }) {
  if (rows.length < 3) return null;
  const pts = radarPoints(rows);
  return (
    <svg width="220" height="200" viewBox="0 0 220 200" role="img" aria-label="问卷汇总雷达">
      {pts.map((p) => <line key={p.label} x1="110" y1="100" x2={p.ax} y2={p.ay} stroke="var(--ln)" />)}
      <polygon points={pts.map((p) => `${p.ax.toFixed(1)},${p.ay.toFixed(1)}`).join(" ")} fill="none" stroke="var(--ln)" />
      <polygon points={pts.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(" ")} fill="var(--cyan)" fillOpacity="0.25" stroke="var(--cyan)" />
    </svg>
  );
}

function SurveyDigest({ d }) {
  const { radar, conflicts, unanswered } = d;
  if (!radar.length && !unanswered.length) return <EmptyState title="还没有问卷结果">问卷回收或陪填后程序自动汇总。</EmptyState>;
  return (
    <section className="pnl pad" aria-label="问卷汇总">
      <div className="row g14 wrap">
        <Radar rows={radar} />
        <div className="f1">
          <div className="row g14 mb8">
            <span className="sub">控制项 <b className="mono">{radar.length}</b></span>
            <span className="sub">矛盾 <b className="mono">{conflicts.length}</b></span>
            <span className="sub">不清楚 / 未答 <b className="mono">{unanswered.length}</b></span>
          </div>
          <div className="tbl-wrap">
          <table className="tbl" aria-label="控制项自评">
            <thead><tr><th align="left">控制项</th><th align="left">平均自评</th><th align="left">份数</th></tr></thead>
            <tbody>{radar.map((r) => <tr key={r.control}><td>{r.control}</td><td className="mono">{r.avg}</td><td className="mono">{r.n}</td></tr>)}</tbody>
          </table>
          </div>
        </div>
      </div>
      {conflicts.length > 0 && (
        <div className="mt8" aria-label="矛盾项"><div className="cap">矛盾项（部门间自评相差 ≥2，已转追问）</div>
          <ul className="lst">{conflicts.map((x) => <li key={x.qid}><span className="mono">{x.qid}</span> · {x.control} <StatusChip tone="danger">部门间矛盾</StatusChip></li>)}</ul></div>)}
      {unanswered.length > 0 && (
        <div className="mt8" aria-label="未答项"><div className="cap">不清楚 / 未答（已转追问）</div>
          <ul className="lst">{unanswered.map((x) => <li key={`${x.qid}-${x.dept}`}><span className="mono">{x.qid}</span> · {x.control} · {x.dept || "—"}</li>)}</ul></div>)}
    </section>
  );
}

function InterviewDigest({ groups }) {
  if (!groups.length) return <EmptyState title="还没有访谈要点">场次收工确认后，要点按检查点聚合到这里，并进事实清单草稿。</EmptyState>;
  return (
    <section className="pnl pad" aria-label="访谈汇总">
      <div className="tbl-wrap">
      <table className="tbl" aria-label="访谈要点按检查点">
        <thead><tr><th align="left">检查点</th><th align="left">要点（部门）</th><th align="left">取证</th></tr></thead>
        <tbody>{groups.map((g) => g.points.map((p, i) => (
          <tr key={p.code}>{i === 0 && <td rowSpan={g.points.length}>{g.checkpoint}</td>}
            <td>{p.statement}<span className="sub"> · {p.dept || "—"}</span></td>
            <td>{p.state === "conflict" ? <StatusChip tone="danger">{p.state_name}</StatusChip> : <span className="sub">{p.state_name || "—"}</span>}</td></tr>)))}
        </tbody>
      </table>
      </div>
    </section>
  );
}

function ObserveDigest({ rows, names }) {
  if (!rows.length) return <EmptyState title="还没有观察记录">观察、技术验证场次回录后按检查点汇总到这里。</EmptyState>;
  const keys = Object.keys(names);
  return (
    <section className="pnl pad" aria-label="观察汇总">
      <div className="tbl-wrap">
      <table className="tbl" aria-label="观察结果按检查点">
        <thead><tr><th align="left">检查点</th>{keys.map((k) => <th key={k} align="left">{names[k]}</th>)}</tr></thead>
        <tbody>{rows.map((r) => <tr key={r.checkpoint}><td>{r.checkpoint}</td>{keys.map((k) => <td key={k} className="mono">{r.counts[k] || 0}</td>)}</tr>)}</tbody>
      </table>
      </div>
    </section>
  );
}

export function CollectDigest({ code, kind }) {
  const [d, bad, load] = useLoad(() => api.collect.digests(code), [code]);
  if (bad) return <LoadFail what="汇总" onRetry={load} />;
  if (!d) return <Loading inline />;
  if (kind === "survey") return <SurveyDigest d={d.survey} />;
  if (kind === "interview") return <InterviewDigest groups={d.interview} />;
  return <ObserveDigest rows={d.observe} names={d.result_names || {}} />;
}

export function SubTabs({ sub, onSub, counts = {} }) {
  return (
    <div className="mb8"><span className="u-seg" role="tablist" aria-label="回收与汇总页签">
      {COLLECT_SUBS.map(([k, n]) => (
        <button key={k} type="button" role="tab" aria-selected={sub === k} className={sub === k ? "on" : ""} onClick={() => onSub(k)}>
          {n}{counts[k] != null && <em>{counts[k]}</em>}
        </button>))}
    </span></div>
  );
}
