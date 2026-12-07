import { sparkPoints } from "../indicatorsBoard.js";

// 六期 A143：看板用的两种小图（折线、环形），纯 SVG，颜色只用 theme.css 令牌。
export function Spark({ values = [], w = 300, h = 60, area = true, label }) {
  const pts = sparkPoints(values, w, h);
  if (!pts) return <div className="sub" style={{ height: h / 2 }}>窗内暂无分段数据</div>;
  const xs = pts.split(" ");
  const first = xs[0].split(",")[0];
  const last = xs[xs.length - 1].split(",")[0];
  return (
    <svg viewBox={`0 0 ${w} ${h}`} width="100%" role="img" aria-label={label} style={{ display: "block", height: "auto" }}>
      {area && xs.length > 1 && <polygon points={`${first},${h} ${pts} ${last},${h}`} fill="var(--cyan-d)" />}
      <polyline points={pts} fill="none" stroke="var(--cyan)" strokeWidth="2" strokeLinejoin="round" />
    </svg>
  );
}

// parts: [{ label, value, color }]；中间写合计
export function Ring({ parts = [], size = 104, center, label }) {
  const r = 40;
  const c = 2 * Math.PI * r;
  const total = parts.reduce((s, p) => s + p.value, 0);
  let off = 0;
  return (
    <svg viewBox="0 0 110 110" width={size} height={size} role="img" aria-label={label} style={{ flex: "none" }}>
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
    <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
      {parts.map((p) => (
        <div key={p.label} className="sub" style={{ color: "var(--tx2)" }}>
          <i style={{ display: "inline-block", width: 8, height: 8, borderRadius: 2, marginRight: 6, background: p.color }} />
          {p.label} <span className="mono">{p.pct !== undefined ? `${p.pct}%` : p.value}</span>
        </div>
      ))}
    </div>
  );
}
