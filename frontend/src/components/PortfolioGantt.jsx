import { useNavigate } from "react-router";
import { bjToday } from "../localDate.js";
import { ganttSpan, isClosing, monthTicks, scaleX } from "../pages/portfolioView.js";

// 六期 issue 2007（60-v10 portfolio“项目与关口”）：每个项目一条起止条，菱形 = 关口（计划日），
// 预测晚于计划时从计划日画虚线到预测日并在预测日画空心菱形；竖线 = 今天。非成员灰显、不可点。
// 数据取 GET /api/portfolio 每行的 plan {start, end, gates: [{stage, planned, predicted, done}]}；没有 plan 的行写“未排期”。
const W = 980, L = 140, R = 960, TOP = 26, ROW = 34;
const color = (r) => (!r.is_member ? "var(--tx3)" : isClosing(r) ? "var(--ok)" : r.tier === "strict" ? "var(--vio)" : "var(--cyan)");
const diamond = (x, y, s = 6) => `${x},${y - s} ${x + s},${y} ${x},${y + s} ${x - s},${y}`;

export default function PortfolioGantt({ rows, today = bjToday() }) {
  const nav = useNavigate();
  const span = ganttSpan(rows, today);
  const x = scaleX(span, L, R);
  const H = TOP + rows.length * ROW + 6;
  const ticks = monthTicks(span);
  const go = (r) => r.is_member && nav(`/project/${encodeURIComponent(r.code)}`);
  return (
    <svg className="ch" data-ch="gantt" viewBox={`0 0 ${W} ${H}`} role="img" aria-label="项目与关口甘特">
      {ticks.map((t) => (
        <g key={t}>
          <line x1={x(t)} x2={x(t)} y1={TOP - 6} y2={H} stroke="var(--ln)" strokeWidth="1" />
          <text x={x(t) + 3} y={TOP - 10} fontSize="11" fill="var(--tx3)">{t.slice(5, 7)} 月</text>
        </g>
      ))}
      {rows.map((r, i) => {
        const y = TOP + i * ROW + ROW / 2;
        const c = color(r);
        const pl = r.plan;
        return (
          <g key={r.code} cursor={r.is_member ? "pointer" : undefined} opacity={r.is_member ? 1 : 0.5}
            role={r.is_member ? "link" : undefined} tabIndex={r.is_member ? 0 : undefined}
            aria-label={`甘特 ${r.code}`} onClick={() => go(r)} onKeyDown={(e) => e.key === "Enter" && go(r)}>
            <text x="0" y={y + 4} fontSize="12" fill="var(--tx2)">{r.code}{r.is_member ? "" : "（非成员）"}</text>
            {pl?.start && pl?.end ? (
              <>
                <rect x={x(pl.start)} y={y - 5} width={Math.max(x(pl.end) - x(pl.start), 2)} height="10" rx="5" fill={c} opacity="0.35" />
                {(pl.gates || []).filter((g) => g.planned).map((g) => {
                  const late = !g.done && g.predicted && g.predicted > g.planned;
                  return (
                    <g key={`${g.stage}-${g.planned}`} aria-label={`关口 ${g.stage} ${g.planned}${late ? ` 预测 ${g.predicted}` : ""}`}>
                      {late && <line x1={x(g.planned)} x2={x(g.predicted)} y1={y} y2={y} stroke="var(--amber)" strokeWidth="1.5" strokeDasharray="4 3" />}
                      {late && <polygon points={diamond(x(g.predicted), y)} fill="none" stroke="var(--amber)" strokeWidth="1.5" />}
                      <polygon points={diamond(x(g.planned), y)} fill={g.done ? c : "var(--s1)"} stroke={c} strokeWidth="1.5" />
                      <text x={x(g.planned)} y={y - 9} fontSize="10" textAnchor="middle" fill="var(--tx3)">{g.stage}</text>
                    </g>
                  );
                })}
              </>
            ) : <text x={L} y={y + 4} fontSize="11" fill="var(--tx3)">未排期</text>}
          </g>
        );
      })}
      <line x1={x(today)} x2={x(today)} y1={TOP - 6} y2={H} stroke="var(--amber)" strokeWidth="1.5" aria-label="今天" />
    </svg>
  );
}
