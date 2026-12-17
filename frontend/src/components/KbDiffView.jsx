import { sideBySide } from "../kbDiff.js";

// 差异视图（总成 6.0 第 5 条：版式认可、本体变更提议、到期异常复核、新旧对比）：左旧右新，逐处标差异
export default function DiffView({ lines, oldLabel = "现行版本", newLabel = "本版" }) {
  const { rows, changes } = sideBySide(lines);
  if (!rows.length) return null;
  const cell = (r, side) => {
    if (r.kind === "hunk") return <div className="hunk">· · ·</div>;
    const t = r[side];
    const mark = (side === "old" ? ["chg", "del"] : ["chg", "add"]).includes(r.kind);
    return <div className={!mark ? "ctx" : side === "old" ? "del" : "add"}>{t || <br />}</div>;
  };
  return (
    <section className="diff" aria-label="差异视图">
      <div className="sb diff-h"><span className="cap">左 {oldLabel} · 右 {newLabel}</span><span className="sub">{changes} 处差异</span></div>
      <div className="grid2">
        <div className="mono diff-b" aria-label={oldLabel}>{rows.map((r, i) => <div key={i}>{cell(r, "old")}</div>)}</div>
        <div className="mono diff-b" aria-label={newLabel}>{rows.map((r, i) => <div key={i}>{cell(r, "new")}</div>)}</div>
      </div>
    </section>
  );
}
