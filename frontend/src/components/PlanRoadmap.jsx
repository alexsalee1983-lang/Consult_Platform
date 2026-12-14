// 六期 A115：⑮ 目标方案与实施路线图（D5 + D7 一个工作页）。只放待你处理；路线图按短 / 中 / 长期出甘特图，
// 项目包缺四要素、追溯不到 D4 发现的措施标红；一键导出合成 Word 与评审 PPT。颜色只用 theme.css 令牌，一色一义：
// 短期 青、中期 琥珀、长期 紫；红只表示要你处理。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { EmptyState } from "./kit.jsx";

const PHASE_COLOR = { 短期: "var(--cyan)", 中期: "var(--tx2)", 长期: "var(--tx3)" };

function Gantt({ rm }) {
  if (!rm.bars.length) return <EmptyState title="实施路线图还没有结构化措施">起草实施路线图后自动出图。</EmptyState>;
  const total = Math.max(rm.horizon, 6);
  const pct = (m) => (m - 1) / total;
  return (
    <div role="img" aria-label="实施路线图甘特图" className="col g4">
      <div className="row g12">
        {rm.phases.map((p) => (
          <span key={p.name} className="sub">
            <span className="rm-sq" style={{ "--c": PHASE_COLOR[p.name] }} />
            {p.name}（第 {p.start}～{p.end} 月）{p.count} 项
          </span>
        ))}
      </div>
      {rm.bars.map((b) => {
        const bad = b.missing.length > 0 || b.untraced.length > 0;
        return (
          <div key={b.id} className="rm-row">
            <span className={`sub ell${bad ? " tx-r" : ""}`} title={b.title}>
              <span className="mono">{b.id}</span> {b.title}
            </span>
            <div className="rm-track">
              <div title={`第 ${b.start}～${b.end} 月 · 追溯 ${b.trace.join("、") || "—"}`}
                className={`rm-bar${bad ? " bad" : ""}`} style={{ "--x": pct(b.start), "--w": ((b.end - b.start + 1) / total) * 100, "--c": PHASE_COLOR[b.phase] }} />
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
        <span className="cap">目标方案与实施路线图</span>
        <span className="sub">措施 {w.roadmap.measures} 项</span>
        <button className="u-btn sm" disabled={busy} onClick={() => exportFile(api.exportPlanWord)}>导出合成 Word</button>
        <button className="u-btn sm" disabled={busy} onClick={() => exportFile(api.exportPlanReview)}>生成评审 PPT</button>
      </div>
      {notice && <div className="sub" role="status">{notice}</div>}
      {w.todo.length > 0 && (
        <div className="col g4">
          <span className="sub">待你处理</span>
          {w.todo.map((t) => (
            <div key={t.kind} className="row wrap">
              <span className="u-chip c-r">{t.count}</span>
              <span className="sub">{t.text}：{t.refs.slice(0, 12).join("、")}{t.refs.length > 12 ? " 等" : ""}</span>
            </div>
          ))}
        </div>
      )}
      <Gantt rm={w.roadmap} />
      {bad.map((b) => (
        <div key={b.id} className="row wrap">
          <span className="mono sub">{b.id}</span>
          {b.missing.map((m) => <span key={m} className="u-chip c-r">缺{m}</span>)}
          {b.untraced.length > 0 && <span className="u-chip c-a">追溯不到差距分析发现：{b.untraced.join("、")}</span>}
        </div>
      ))}
    </section>
  );
}
