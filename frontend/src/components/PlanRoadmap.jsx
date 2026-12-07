// 六期 A115：⑮ 目标方案与实施路线图（D5 + D7 一个工作页）。只放待你处理；路线图按短 / 中 / 长期出甘特图，
// 项目包缺四要素、追溯不到 D4 发现的措施标红；一键导出合成 Word 与评审 PPT。颜色只用 theme.css 令牌，一色一义：
// 短期 青、中期 琥珀、长期 紫；红只表示要你处理。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { EmptyState } from "./kit.jsx";

const PHASE_COLOR = { 短期: "var(--cyan)", 中期: "var(--amber)", 长期: "var(--vio)" };

function Gantt({ rm }) {
  if (!rm.bars.length) return <EmptyState title="路线图还没有结构化措施">起草整改路线图后自动出图。</EmptyState>;
  const total = Math.max(rm.horizon, 6);
  const pct = (m) => `${((m - 1) / total) * 100}%`;
  return (
    <div role="img" aria-label="实施路线图甘特图" style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <div className="row" style={{ gap: 12 }}>
        {rm.phases.map((p) => (
          <span key={p.name} className="sub">
            <span style={{ display: "inline-block", width: 10, height: 10, borderRadius: 2, background: PHASE_COLOR[p.name], marginRight: 4 }} />
            {p.name}（第 {p.start}～{p.end} 月）{p.count} 项
          </span>
        ))}
      </div>
      {rm.bars.map((b) => {
        const bad = b.missing.length > 0 || b.untraced.length > 0;
        return (
          <div key={b.id} style={{ display: "grid", gridTemplateColumns: "220px 1fr", gap: 8, alignItems: "center" }}>
            <span className="sub" title={b.title} style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", color: bad ? "var(--crim)" : undefined }}>
              <span className="mono">{b.id}</span> {b.title}
            </span>
            <div style={{ position: "relative", height: 14, background: "var(--s2)", borderRadius: 3 }}>
              <div title={`第 ${b.start}～${b.end} 月 · 追溯 ${b.trace.join("、") || "—"}`}
                style={{ position: "absolute", left: pct(b.start), width: `${((b.end - b.start + 1) / total) * 100}%`, top: 0, bottom: 0,
                  background: PHASE_COLOR[b.phase], borderRadius: 3, outline: bad ? "2px solid var(--crim)" : "none" }} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

export default function PlanRoadmap({ code, tick }) {
  const [w, setW] = useState(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  useEffect(() => { api.planWorkpage(code).then(setW).catch(() => setW(null)); }, [code, tick]);
  if (!w) return null;

  async function exportFile(fn) {
    setBusy(true);
    setNotice("");
    try {
      const r = await fn(code);
      setNotice(`已导出 ${r.name}${r.exportId ? `（导出编号 ${r.exportId}）` : ""}`);
    } catch (e) {
      setNotice(`导出失败：${e.message}`);
    } finally {
      setBusy(false);
    }
  }

  const bad = w.roadmap.bars.filter((b) => b.missing.length || b.untraced.length);
  return (
    <section className="pnl pad" aria-label="目标方案与实施路线图">
      <div className="sb">
        <span className="cap">目标方案与实施路线图（D5 + D7）</span>
        <span className="sub">措施 {w.roadmap.measures} 项</span>
        <button className="btn sm" disabled={busy} onClick={() => exportFile(api.exportPlanWord)}>导出合成 Word</button>
        <button className="btn sm" disabled={busy} onClick={() => exportFile(api.exportPlanReview)}>生成评审 PPT</button>
      </div>
      {notice && <div className="sub" role="status">{notice}</div>}
      {w.todo.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <span className="sub">待你处理</span>
          {w.todo.map((t) => (
            <div key={t.kind} className="row" style={{ flexWrap: "wrap" }}>
              <span className="chip c-r">{t.count}</span>
              <span className="sub">{t.text}：{t.refs.slice(0, 12).join("、")}{t.refs.length > 12 ? " 等" : ""}</span>
            </div>
          ))}
        </div>
      )}
      <Gantt rm={w.roadmap} />
      {bad.map((b) => (
        <div key={b.id} className="row" style={{ flexWrap: "wrap" }}>
          <span className="mono sub">{b.id}</span>
          {b.missing.map((m) => <span key={m} className="chip c-r">缺{m}</span>)}
          {b.untraced.length > 0 && <span className="chip c-a">追溯不到 D4 发现：{b.untraced.join("、")}</span>}
        </div>
      ))}
    </section>
  );
}
