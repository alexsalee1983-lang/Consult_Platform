import { sparkPoints } from "../indicatorsBoard.js";

// 六期 A252（总成 2.11 断言 3）：SVG 文字按宽度折行，最多两行，超出省略并悬停显示全称。宽度按字估（中文 1 字号宽，其余 0.6），偏保守。
export const textW = (s, fs) => [...String(s ?? "")].reduce((w, ch) => w + (ch.charCodeAt(0) > 0x2e80 ? fs : fs * 0.6), 0);
export function labelLines(text, maxW, fs, max = 2) {
  const lines = [];
  let cur = "";
  for (const ch of String(text ?? "")) {
    if (cur && textW(cur + ch, fs) > maxW) {
      if (lines.length === max - 1) {
        let t = cur;
        while (t && textW(`${t}…`, fs) > maxW) t = t.slice(0, -1);
        return { lines: [...lines, `${t}…`], cut: true };
      }
      lines.push(cur);
      cur = "";
    }
    cur += ch;
  }
  return { lines: cur ? [...lines, cur] : lines, cut: false };
}
// x、y 为首行（单行时即该行）基线位置；多行时整体上移半行保持居中。bound 给画布宽时，居中文字整体挪进画布
export function SvgLabel({ x, y, fs, maxW, max = 2, bound, textAnchor = "start", children, ...rest }) {
  const full = String(children ?? "");
  const { lines, cut } = labelLines(full, maxW, fs, max);
  const lh = Math.round(fs * 1.2);
  const w = Math.max(0, ...lines.map((l) => textW(l, fs)));
  const cx = bound && textAnchor === "middle" ? Math.min(Math.max(x, w / 2 + 1), bound - w / 2 - 1) : x;
  const y0 = y - ((lines.length - 1) * lh) / 2;
  return (
    <text x={cx} y={y0} fontSize={fs} textAnchor={textAnchor} {...rest}>
      {cut && <title>{full}</title>}
      {lines.map((l, i) => <tspan key={i} x={cx} dy={i ? lh : 0}>{l}</tspan>)}
    </text>
  );
}

// 六期 A143：看板用的两种小图（折线、环形），纯 SVG，颜色只用 theme.css 令牌。
// 总成 2.5 图表尺寸三档（负责人 12-17 上调）：概览小卡图 128px、主图 240～280px、详情图 300～400px；
// 主图 / 详情图在 CSS（.ch-main / .ch-detail）里随卡宽在区间内伸缩，这里给 SVG 固定尺寸时的取值。
export const CHART_H = { card: 128, main: 260, detail: 340 };

// tier="card"：小卡档，高 128px、横向铺满（迷你累积线）
export function Spark({ values = [], w = 300, h = 60, area = true, label, tier }) {
  const pts = sparkPoints(values, w, h);
  if (!pts) return <div className="sub spark-na">窗内暂无分段数据</div>;
  const xs = pts.split(" ");
  const first = xs[0].split(",")[0];
  const last = xs[xs.length - 1].split(",")[0];
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" role="img" aria-label={label} className="spark"
      {...(tier ? { height: CHART_H[tier], preserveAspectRatio: "none" } : {})}>
      {area && xs.length > 1 && <polygon points={`${first},${h} ${pts} ${last},${h}`} fill="var(--cyan-d)" />}
      <polyline points={pts} fill="none" stroke="var(--cyan)" strokeWidth="2" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

// parts: [{ label, value, color }]；中间写合计
export function Ring({ parts = [], size = CHART_H.card, center, label }) {
  const r = 40;
  const c = 2 * Math.PI * r;
  const total = parts.reduce((s, p) => s + p.value, 0);
  let off = 0;
  return (
    <svg viewBox="0 0 110 110" width={size} height={size} role="img" aria-label={label} className="f-none">
      <circle cx="55" cy="55" r={r} fill="none" stroke="var(--s3)" strokeWidth="14" />
      {total > 0 && parts.map((p) => {
        const len = (p.value / total) * c;
        const el = (
          <circle key={p.label} cx="55" cy="55" r={r} fill="none" stroke={p.color} strokeWidth="14"
            strokeDasharray={`${len} ${c - len}`} strokeDashoffset={-off} transform="rotate(-90 55 55)" />
        );
        off += len;
        return el;
      })}
      {center !== undefined && (
        <text x="55" y="61" textAnchor="middle" fill="var(--tx)" fontSize="18" fontWeight="700">{center}</text>
      )}
    </svg>
  );
}

export function Legend({ parts }) {
  return (
    <div className="chart-legend">
      {parts.map((p) => (
        <div key={p.label} className="sub">
          <i style={{ "--c": p.color }} />
          {p.label} <span className="mono">{p.pct !== undefined ? `${p.pct}%` : p.value}</span>
        </div>
      ))}
    </div>
  );
}

// 六期 #1149 D13：五灯小雷达（54-v4 radar）。四圈 25/50/75/100，红虚线为警戒圈；点按灯色（一色一义：绿正常、琥珀注意、红要处理、灰没有数据）。
// items: [{ axis, score(0～100), light: ok|y|r|g, why }]
export const LIGHT_COLOR = { ok: "var(--ok)", y: "var(--amber)", r: "var(--crim)", g: "var(--tx3)" };
export const LIGHT_NAME = { ok: "正常", y: "注意", r: "要处理", g: "没有数据" };
export function radarPt(i, n, v, c, R) {
  const a = -Math.PI / 2 + (i * 2 * Math.PI) / n;
  return [+(c + (R * v) / 100 * Math.cos(a)).toFixed(1), +(c + (R * v) / 100 * Math.sin(a)).toFixed(1)];
}
export function Radar({ items = [], size = CHART_H.main, pad = 26, warn = 60, label }) {
  const n = items.length;
  if (!n) return null;
  const c = size / 2;
  const R = c - pad;
  const poly = (v) => items.map((x, i) => radarPt(i, n, typeof v === "function" ? v(x) : v, c, R).join(",")).join(" ");
  return (
    <svg viewBox={`0 0 ${size} ${size}`} width={size} height={size} role="img" aria-label={label} className="f-none" data-ch="radar">
      {[25, 50, 75, 100].map((r) => <polygon key={r} points={poly(r)} fill="none" stroke="var(--ln2)" strokeWidth="1" />)}
      {warn > 0 && <polygon points={poly(warn)} fill="none" stroke="var(--crim)" strokeWidth="1" strokeDasharray="3 3" opacity=".7" />}
      {items.map((x, i) => {
        const [x2, y2] = radarPt(i, n, 100, c, R);
        const [lx, ly] = radarPt(i, n, 128, c, R);
        return (
          <g key={x.axis}>
            <line x1={c} y1={c} x2={x2} y2={y2} stroke="var(--ln2)" />
            <SvgLabel x={lx} y={ly + 3.5} fs={9.5} maxW={Math.max(pad * 2, size * 0.36)} bound={size} textAnchor="middle" fill="var(--tx2)">{x.axis}</SvgLabel>
          </g>
        );
      })}
      {/* #2566 v10.2 health：items[].base = 30 天前，画灰虚线（有才画） */}
      {items.some((x) => x.base != null) && <polygon data-base="1" points={poly((x) => x.base ?? 0)} fill="none" stroke="var(--tx3)" strokeWidth="1.5" strokeDasharray="4 3" />}
      <polygon points={poly((x) => x.score)} fill="var(--cyan-d)" stroke="var(--cyan)" strokeWidth="2" />
      {items.map((x, i) => {
        const [px, py] = radarPt(i, n, x.score, c, R);
        return (
          <circle key={x.axis} cx={px} cy={py} r="3.5" fill={LIGHT_COLOR[x.light] || "var(--tx3)"} data-light={x.light}>
            <title>{`${x.axis}：${LIGHT_NAME[x.light] || ""}${x.why ? ` · ${x.why}` : ""}`}</title>
          </circle>
        );
      })}
    </svg>
  );
}

// 六期 #2009（60-v10 auditlog 近 7 天事件 · 按类别）：逐日堆叠柱。days: ["01-02", …]；series: [{ label, values, color }]
// #2189：tier="detail" 用详情档（300～400px，总成 2.5），默认主图档
export function StackBars({ days = [], series = [], w = 980, h = 200, label, tier }) {
  const tot = days.map((_, i) => series.reduce((a, s) => a + (s.values[i] || 0), 0));
  const max = Math.max(1, ...tot);
  const top = 12, bot = 22, slot = w / Math.max(1, days.length), bw = Math.min(56, slot * 0.5);
  const sy = (v) => ((h - top - bot) * v) / max;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className={tier === "detail" ? "ch-detail" : "ch-main"} role="img" aria-label={label}>
      <line x1="0" x2={w} y1={h - bot} y2={h - bot} stroke="var(--ln2)" />
      {days.map((d, i) => {
        const x = slot * i + (slot - bw) / 2;
        let y = h - bot;
        return (
          <g key={d}>
            {series.map((s) => {
              const v = s.values[i] || 0;
              if (!v) return null;
              const hh = Math.max(1, sy(v));
              y -= hh;
              return <rect key={s.label} x={x} y={y} width={bw} height={hh} fill={s.color}><title>{`${d} ${s.label}：${v}`}</title></rect>;
            })}
            <text x={x + bw / 2} y={h - 6} textAnchor="middle" fontSize="11" fill="var(--tx3)">{d}</text>
          </g>
        );
      })}
    </svg>
  );
}
