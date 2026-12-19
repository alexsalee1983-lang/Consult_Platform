import { radarPoints } from "../closeoutTeam.js";

// issue 1531（A231，v7 p59-wrapup 复盘与沉淀图）：计划与实际对比线（人日累积）、签字前改动率趋势（返工）、客户回访雷达。
// 只用结项清单 retro_summary 与回访记录已有的数，缺数据的图不画；颜色只用 theme.css 令牌。
const W = 300;
const H = 150;
const P = 28;

export function PlanLine({ md }) {
  if (!md || !(md.base > 0)) return null;
  const weeks = Math.max(1, md.weeks || 12);
  const actual = Array.isArray(md.actual) ? md.actual : [];
  const top = Math.max(md.base + (md.changes || 0), ...actual, 1);
  const x = (w) => P + (w / weeks) * (W - P - 8);
  const y = (v) => H - P + 8 - (v / top) * (H - P - 8);
  const line = (total) => `${x(0)},${y(0)} ${x(weeks)},${y(total)}`;
  return (
    <section className="pnl pad mw0 f1" aria-label="计划与实际对比线">
      <span className="cap">计划与实际（人日累积）</span>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img">
        <line x1={P} y1={y(0)} x2={W - 8} y2={y(0)} stroke="var(--ln2)" />
        <polyline points={line(md.base)} fill="none" stroke="var(--tx3)" strokeDasharray="4 3" data-k="plan" />
        {md.changes > 0 && <polyline points={line(md.base + md.changes)} fill="none" stroke="var(--amber)" strokeDasharray="2 2" data-k="contract" />}
        {actual.length > 0 && (
          <polyline points={actual.map((v, i) => `${x(i + 1)},${y(v)}`).join(" ")} fill="none" stroke="var(--cyan)" strokeWidth={2} data-k="actual" />
        )}
        <text x={W - 8} y={y(md.base) - 4} textAnchor="end" fill="var(--tx3)" fontSize="10">计划 {md.base}</text>
        <text x={P} y={H - 4} fill="var(--tx3)" fontSize="10">第 0 周</text>
        <text x={W - 8} y={H - 4} textAnchor="end" fill="var(--tx3)" fontSize="10">第 {weeks} 周</text>
      </svg>
      <div className="sub">{actual.length ? "实线为实际人日" : "实际人日确认接入后画实线"}{md.changes > 0 ? `；含已生效变更 +${md.changes}` : ""}</div>
    </section>
  );
}

export function EditTrend({ er }) {
  const xs = er?.deliverables || [];
  if (!xs.length) return null;
  const x = (i) => P + (xs.length === 1 ? 0.5 : i / (xs.length - 1)) * (W - P - 8);
  const y = (r) => H - P + 8 - Math.min(1, r) * (H - P - 8);
  return (
    <section className="pnl pad mw0 f1" aria-label="返工与改动率趋势">
      <span className="cap">签字前改动率（按签署顺序）</span>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img">
        <line x1={P} y1={y(0)} x2={W - 8} y2={y(0)} stroke="var(--ln2)" />
        <polyline points={xs.map((d, i) => `${x(i)},${y(d.rate)}`).join(" ")} fill="none" stroke="var(--cyan)" strokeWidth={2} />
        {xs.map((d, i) => (
          <g key={d.code + i} data-k="rate">
            <circle cx={x(i)} cy={y(d.rate)} r={3.5} fill="var(--cyan)" />
            <text x={x(i)} y={y(d.rate) - 6} textAnchor="middle" fill="var(--tx2)" fontSize="10">{Math.round(d.rate * 100)}%</text>
            <text x={x(i)} y={H - 4} textAnchor="middle" fill="var(--tx3)" fontSize="10">第 {i + 1} 份</text>
          </g>
        ))}
      </svg>
      <div className="sub">改动率高说明返工多，进档位校准</div>
    </section>
  );
}

export function RevisitRadar({ rv }) {
  const rec = rv?.record;
  const qs = (rv?.questions || []).filter((q) => q.key !== "recommend");
  if (!rec || qs.length < 3) return null;
  const keys = qs.map((q) => q.key);
  const R = 52;
  const cx = W / 2;
  const cy = 74;
  const full = radarPoints(Object.fromEntries(keys.map((k) => [k, 5])), keys, cx, cy, R);
  const pts = radarPoints(rec.scores, keys, cx, cy, R);
  return (
    <section className="pnl pad mw0 f1" aria-label="回访雷达">
      <span className="cap">客户回访（5 分制）</span>
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img">
        <polygon points={full.map((p) => p.join(",")).join(" ")} fill="none" stroke="var(--ln2)" />
        {full.map((p, i) => <line key={keys[i]} x1={cx} y1={cy} x2={p[0]} y2={p[1]} stroke="var(--ln)" />)}
        <polygon points={pts.map((p) => p.join(",")).join(" ")} fill="var(--cyan-d)" stroke="var(--cyan)" strokeWidth={2} data-k="score" />
        {full.map((p, i) => (
          <text key={keys[i]} x={p[0] + (p[0] > cx + 1 ? 6 : p[0] < cx - 1 ? -6 : 0)} y={p[1] + (p[1] > cy ? 14 : -6)}
            textAnchor={p[0] > cx + 1 ? "start" : p[0] < cx - 1 ? "end" : "middle"} fill="var(--tx2)" fontSize="10">
            {qs[i].text} {rec.scores[keys[i]]}
          </text>
        ))}
      </svg>
      <div className="sub">是否愿意推荐：{rec.recommend ? "是" : "否"}</div>
    </section>
  );
}

export default function RetroCharts({ summary, revisit }) {
  const any = summary?.mandays?.base > 0 || summary?.edit_rate?.deliverables?.length || revisit?.record;
  if (!any) return null;
  return (
    <section className="row g8 wrap mt8" aria-label="复盘图">
      <PlanLine md={summary?.mandays} />
      <EditTrend er={summary?.edit_rate} />
      <RevisitRadar rv={revisit} />
    </section>
  );
}
