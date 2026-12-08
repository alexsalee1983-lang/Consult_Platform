import { PHASES } from "../api.js";

export function PhaseBar({ phase }) {
  return (
    <div aria-label={`阶段：${PHASES[phase]}`} style={{ display: "flex", gap: 3 }}>
      {PHASES.map((name, i) => (
        <i key={name} title={name} style={{ flex: 1, height: 4, borderRadius: "var(--r-1)",
          background: i < phase ? "var(--ok)" : i === phase ? "var(--amber)" : "var(--s3)" }} />
      ))}
    </div>
  );
}

export function Loading({ error }) {
  if (error) return <div className="pnl pad err">加载失败：{error.message || String(error)}</div>;
  return <div className="pnl pad sub">加载中……</div>;
}

