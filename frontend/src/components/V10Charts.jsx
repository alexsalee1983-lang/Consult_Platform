// 六期 #2037（v10 对齐第 4 步 · 管理规则组）：管理规则各页的小图，口径同 60-v10 演示稿。
// 颜色只用 theme.css 令牌；一色一义：绿 = 已过 / 正常，琥珀 = 当前 / 待你，红 = 超阈值，灰 = 未到 / 没有数据。
import { textW } from "./charts.jsx";

const TONE = { d: "var(--ok)", c: "var(--amber)", r: "var(--crim)", "": "var(--s3)" };

// 步骤链：steps = [{ label, state: "d"|"c"|"r"|"" , n? }]，横向等宽方块 + 箭头
export function StepChain({ steps = [], label, w = 560 }) {
  const n = Math.max(steps.length, 1);
  const gap = 18;
  const bw = (w - gap * (n - 1)) / n;
  return (
    <svg viewBox={`0 0 ${w} 46`} width="100%" role="img" aria-label={label} className="ch">
      {steps.map((s, i) => {
        const x = i * (bw + gap);
        const t = s.n === undefined ? s.label : `${s.label} ${s.n}`;
        const fs = textW(t, 12) > bw - 8 ? 10 : 12;
        return (
          <g key={s.label}>
            <rect x={x} y={6} width={bw} height={30} rx={6} fill={TONE[s.state || ""]} opacity={s.state ? 0.9 : 1} />
            <text x={x + bw / 2} y={25} textAnchor="middle" fontSize={fs} fill={s.state ? "var(--s1)" : "var(--tx2)"}>{t}</text>
            {i < n - 1 && <path d={`M${x + bw + 4} 21 h${gap - 8}`} stroke="var(--tx3)" strokeWidth="2"/>}
          </g>
        );
      })}
    </svg>
  );
}

// 竖条：values = [{ label, value, hot? }]；line = 阈值线（同单位），缺数时只画底线与“没有数据”
export function MiniBars({ values = [], line, label, unit = "", w = 560, h = 120 }) {
  const max = Math.max(line || 0, ...values.map((v) => v.value || 0), 1);
  const bw = values.length ? w / values.length : w;
  const y = (v) => h - 18 - (v / max) * (h - 30);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" role="img" aria-label={label} className="ch">
      <line x1="0" x2={w} y1={h - 18} y2={h - 18} stroke="var(--s3)" />
      {values.map((v, i) => (
        <rect key={`${v.label}-${i}`} x={i * bw + 2} y={y(v.value || 0)} width={Math.max(bw - 4, 1)} height={h - 18 - y(v.value || 0)}
          rx={2} fill={v.hot || (line && v.value > line) ? "var(--crim)" : "var(--cyan)"}><title>{`${v.label} ${v.value}${unit}`}</title></rect>
      ))}
      {line ? <line x1="0" x2={w} y1={y(line)} y2={y(line)} stroke="var(--amber)" strokeDasharray="4 3" /> : null}
      {!values.length && <text x={w / 2} y={h / 2} textAnchor="middle" fontSize="12" fill="var(--tx3)">没有数据</text>}
    </svg>
  );
}

// 多折线：x = 横轴标签；series = [{ label, values, color }]；line = 阈值线（同单位，琥珀虚线），超阈值的点标红（#2449 v10 padmin p95）
export function MultiLine({ x = [], series = [], line, label, unit = "", w = 560, h = 120 }) {
  const max = Math.max(line || 0, ...series.flatMap((s) => s.values.map((v) => v || 0)), 1);
  const step = x.length > 1 ? w / (x.length - 1) : w;
  const px = (i) => (x.length > 1 ? i * step : w / 2);
  const y = (v) => h - 18 - (v / max) * (h - 30);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" role="img" aria-label={label} className="ch" data-ch="line">
      <line x1="0" x2={w} y1={h - 18} y2={h - 18} stroke="var(--s3)" />
      {line ? <line x1="0" x2={w} y1={y(line)} y2={y(line)} stroke="var(--amber)" strokeDasharray="4 3" /> : null}
      {x.length > 0 && series.map((s) => (
        <g key={s.label}>
          <polyline fill="none" stroke={s.color} strokeWidth="2" points={s.values.map((v, i) => `${px(i)},${y(v || 0)}`).join(" ")} />
          {s.values.map((v, i) => (
            <circle key={i} cx={px(i)} cy={y(v || 0)} r={line && v > line ? 3.5 : 2} fill={line && v > line ? "var(--crim)" : s.color}>
              <title>{`${s.label} ${x[i]} ${v || 0}${unit}`}</title>
            </circle>
          ))}
        </g>
      ))}
      {!x.length && <text x={w / 2} y={h / 2} textAnchor="middle" fontSize="12" fill="var(--tx3)">没有数据</text>}
    </svg>
  );
}

// 热力格：rows = [{ label, cells: [number|null] }]，cols = 列名；格内写数字，深浅按占最大值比例
export function HeatGrid({ rows = [], cols = [], label, w = 560 }) {
  const lw = 150;
  const cw = cols.length ? (w - lw) / cols.length : 0;
  const rh = 24;
  const h = 22 + rows.length * rh;
  const max = Math.max(1, ...rows.flatMap((r) => r.cells.map((c) => c || 0)));
  return (
    <svg viewBox={`0 0 ${w} ${Math.max(h, 46)}`} width="100%" role="img" aria-label={label} className="ch">
      {cols.map((c, j) => <text key={c} x={lw + j * cw + cw / 2} y={14} textAnchor="middle" fontSize="10" fill="var(--tx3)">{c.slice(0, 4)}</text>)}
      {rows.map((r, i) => (
        <g key={r.label}>
          <text x={0} y={22 + i * rh + 16} fontSize="11" fill="var(--tx2)">{r.label.slice(0, 12)}</text>
          {r.cells.map((v, j) => (
            <g key={cols[j] || j}>
              <rect x={lw + j * cw + 1} y={22 + i * rh} width={cw - 2} height={rh - 2} rx={3}
                fill={v ? "var(--cyan)" : "var(--s3)"} opacity={v ? 0.25 + 0.75 * (v / max) : 1} />
              <text x={lw + j * cw + cw / 2} y={22 + i * rh + 15} textAnchor="middle" fontSize="11" fill="var(--tx)">{v ?? "—"}</text>
            </g>
          ))}
        </g>
      ))}
      {!rows.length && <text x={w / 2} y={30} textAnchor="middle" fontSize="12" fill="var(--tx3)">没有数据</text>}
    </svg>
  );
}

// 分段条：parts = [{ label, value, color }]，一条横向堆叠，下方写标签（模板锁定条款 / 变量占比）
export function StackBar({ parts = [], label, w = 460 }) {
  const tot = parts.reduce((s, p) => s + p.value, 0) || 1;
  let x = 0;
  return (
    <svg viewBox={`0 0 ${w} 54`} width="100%" role="img" aria-label={label} className="ch">
      {parts.map((p) => {
        const pw = (p.value / tot) * w;
        const el = (
          <g key={p.label}>
            <rect x={x} y={6} width={Math.max(pw - 3, 1)} height={20} rx={4} fill={p.color} />
            <text x={x + 4} y={44} fontSize="11" fill="var(--tx2)">{`${p.label} ${p.value}`}</text>
          </g>
        );
        x += pw;
        return el;
      })}
    </svg>
  );
}
