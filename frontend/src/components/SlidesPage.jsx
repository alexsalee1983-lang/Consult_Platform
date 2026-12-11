// #1146：中期汇报 / 方案评审 / 结项汇报三个材料页（54-v4 n3-slides / n4-slides / n5-slides）。复用启动会材料页的模式：
// 从上游交付件生成 → 内部评审签字（在交付件页）→ 导出。后端全用已有接口，不新增：中期汇报 PPT 由差距分析报告抽页（A113），
// 评审 PPT 由目标方案 + 路线图抽页（A115），待决取舍点取关键方向里未定的（A129），结项汇报走 A118（起草不落库，人核后写入）。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { delivName } from "../delivNames.js";
import { Loading } from "./common.jsx";
import { EmptyState, PageHeader, StatusChip } from "./kit.jsx";
import RelLink from "./RelLink.jsx";
import { delivTo } from "../cockpit/navTree.js";

export const SLIDES = {
  "n3-slides": {
    cap: "3 中期汇报 · 项目经理", title: "中期汇报材料", from: "D4", ppt: "midtermPpt", label: "生成中期汇报 PPT",
    desc: "从差距分析报告抽页生成；内部评审（会前 3 个工作日）签字后导出投屏",
    outline: ["总体结论", "差距热力图", "前 5 项高风险", "请您确认（会上逐条点）"],
  },
  "n4-slides": {
    cap: "4 方案评审 · 项目经理", title: "方案评审材料", from: "D5", ppt: "exportPlanReview", label: "生成评审 PPT", points: true,
    desc: "上会评的是目标方案 + 路线图 + 待客户决定的取舍点；制度包不上会逐条评，走批注",
    outline: ["目标方案要点", "实施路线图（短 / 中 / 长期）", "待您决定的取舍点", "制度包清单与批注方式"],
  },
  "n5-slides": {
    cap: "5 结项汇报 · 项目经理", title: "结项汇报材料", from: "D8", closing: true,
    desc: "从客户确认版差距分析与定稿方案取要点；Agent 起草结论与预判问答，你核过后写入，内部评审签字后导出",
    outline: ["结论", "差距分析要点", "方案与路线图要点", "备用页：预判问答"],
  },
};

const deliv = delivTo;   // #1236：交付件工作台在所属工序页

export default function SlidesPage({ code, seg }) {
  const c = SLIDES[seg];
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const run = async (fn, ok = "") => {
    setBusy(true);
    setMsg("");
    try { await fn(); if (ok) setMsg(ok); } catch (e) { setMsg(e.message || "操作失败"); } finally { setBusy(false); }
  };
  const exportPpt = () => run(() => (c.closing ? api.exportPpt(code, c.from) : api[c.ppt](code)));

  return (
    <div className="desk">
      <PageHeader cap={c.cap} title={c.title} desc={c.desc}>
        <button type="button" className="btnp" disabled={busy} onClick={exportPpt}>{c.closing ? "导出结项汇报 PPT" : c.label}</button>
      </PageHeader>
      {msg && <div className="sub" role="status">{msg}</div>}
      <div className="grid-main">
        <div className="desk">
          {c.closing ? <ClosingDraft code={code} busy={busy} run={run} /> : c.points && <ReviewPoints code={code} />}
          <section className="pnl pad" aria-label="页面结构">
            <h2 className="h2">页面结构</h2>
            <ol className="lst">{c.outline.map((x) => <li key={x}>{x}</li>)}</ol>
            <div className="sub">本材料为差距分析与整改建议，不构成测评或认证结论。</div>
          </section>
        </div>
        <aside className="pnl pad" aria-label="生成与评审">
          <div className="cap">生成 → 内部评审 → 导出</div>
          <div className="sub">内容来源：{delivName(c.from)}{c.from === "D5" ? "、实施路线图" : ""}。改内容在来源交付件里改，材料重新生成即同步。</div>
          <RelLink to={deliv(code, c.from)}>{delivName(c.from)} · 内部评审与签字</RelLink>
        </aside>
      </div>
    </div>
  );
}

// 方案评审材料：关键方向里还没定的，就是“待您决定的取舍点”（评审 PPT 同一份数据）
function ReviewPoints({ code }) {
  const [v, setV] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => { api.tradeoffs(code).then(setV).catch((e) => setError(e.message || "加载失败")); }, [code]);
  if (!v) return <Loading error={error} />;
  const pending = (v.directions || []).filter((d) => d.state === "pending");
  return (
    <section className="pnl pad" aria-label="待您决定的取舍点">
      <div className="sb"><h2 className="h2">待您决定的取舍点</h2><StatusChip tone={pending.length ? "warn" : "ok"}>{pending.length} 个</StatusChip></div>
      {pending.length === 0 ? <div className="sub">关键方向都已定，评审会不需要客户现场取舍。</div> : (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>方向</th><th>候选</th></tr></thead>
            <tbody>{pending.map((d) => <tr key={d.id}><td>方向 {d.no} {d.title}</td><td>{(d.candidates || []).join(" / ")}</td></tr>)}</tbody>
          </table>
        </div>
      )}
      <RelLink to={`/project/${encodeURIComponent(code)}/n4-plan`}>方案与制度 · 关键方向</RelLink>
    </section>
  );
}

// 结项汇报材料：汇报对象（启动会回流 C 类候选）、时长、回避话题 → Agent 起草 → 人改 → 写入
function ClosingDraft({ code, busy, run }) {
  const [v, setV] = useState(null);
  const [error, setError] = useState("");
  const [audience, setAudience] = useState("");
  const [minutes, setMinutes] = useState(30);
  const [avoid, setAvoid] = useState("");
  const [d, setD] = useState(null);
  useEffect(() => {
    api.closingReport(code).then((x) => {
      setV(x);
      setMinutes(x.minutes || 30);
      setAudience(x.audience_candidates?.[0]?.value || "");
    }).catch((e) => setError(e.message || "加载失败"));
  }, [code]);
  if (!v) return <Loading error={error} />;
  const topics = avoid.split(/[，,、\n]/).map((x) => x.trim()).filter(Boolean);
  const base = { audience, minutes: Number(minutes) || 30, avoid: topics };
  const draft = () => run(async () => setD(await api.closingReportDraft(code, base)));
  const write = () => run(async () => {
    const r = await api.closingReportWrite(code, { ...base, conclusion: d.conclusion, qa: d.qa.filter((x) => x.q.trim()) });
    if (!r.written) throw new Error("内容与已写入的一致，没有改动");
  }, "已写入结项汇报，去内部评审签字后导出");
  const setQa = (i, k, val) => setD({ ...d, qa: d.qa.map((x, j) => (j === i ? { ...x, [k]: val } : x)) });
  const none = !v.counts?.gap && !v.counts?.plan;

  return (
    <section className="pnl pad" aria-label="起草结项汇报">
      <h2 className="h2">起草</h2>
      {(v.missing || []).length > 0 && (
        <ul className="lst">{v.missing.map((m) => <li key={m.code}><StatusChip tone="warn">未取</StatusChip> {delivName(m.code)}还没有签字定稿，要点暂不取</li>)}</ul>
      )}
      <div className="row">
        <label>汇报对象 <input list="closing-aud" value={audience} onChange={(e) => setAudience(e.target.value)} /></label>
        <datalist id="closing-aud">{(v.audience_candidates || []).map((a) => <option key={a.key} value={a.value}>{a.label}</option>)}</datalist>
        <label>时长（分钟） <input type="number" min={5} max={180} value={minutes} onChange={(e) => setMinutes(e.target.value)} /></label>
        <label>回避话题 <input placeholder="用顿号分隔，不进材料" value={avoid} onChange={(e) => setAvoid(e.target.value)} /></label>
      </div>
      {none ? <EmptyState title="还没有可取的要点">差距分析报告客户确认版签字或方案定稿签字后再起草。</EmptyState> : (
        <button type="button" className="btn" disabled={busy} onClick={draft}>{d ? "重新起草" : "Agent 起草结论与预判问答"}</button>
      )}
      {d && (
        <div className="desk mt8" aria-label="草稿">
          <div className="sub">约 {d.pages} 页；差距要点 {d.gap.length} 条、方案要点 {d.plan.length} 条{d.removed ? `；按回避话题剔除 ${d.removed} 条` : ""}</div>
          <label>结论（先行，一到三句）<textarea aria-label="结论" value={d.conclusion} onChange={(e) => setD({ ...d, conclusion: e.target.value })} /></label>
          <div className="cap">预判问答</div>
          {d.qa.map((x, i) => (
            <div key={i} className="row" aria-label={`问答 ${i + 1}`}>
              <textarea aria-label={`问 ${i + 1}`} value={x.q} onChange={(e) => setQa(i, "q", e.target.value)} />
              <textarea aria-label={`答 ${i + 1}`} value={x.a} onChange={(e) => setQa(i, "a", e.target.value)} />
              <button type="button" className="btn sm" onClick={() => setD({ ...d, qa: d.qa.filter((_, j) => j !== i) })}>删</button>
            </div>
          ))}
          <div className="row">
            <button type="button" className="btn sm" disabled={d.qa.length >= 8} onClick={() => setD({ ...d, qa: [...d.qa, { q: "", a: "" }] })}>加一问</button>
            <button type="button" className="btnp" disabled={busy || !d.conclusion.trim()} onClick={write}>写入结项汇报</button>
          </div>
        </div>
      )}
    </section>
  );
}
