import { useEffect, useState } from "react";
import { api } from "../api.js";
import { delivName } from "../delivNames.js";
import { AgentButton } from "./ModelDown.jsx";
import { useDraftBasis } from "./draftBasis.js";

// 六期 #1149 D14：结项汇报起草（后端 A118 closing-report 三个接口的前端）。挂在结项汇报交付件页。
// 汇报对象（启动会回流候选）+ 时长 + 回避话题 → Agent 起草结论与预判问答（经网关，不落库）→ 人核改 → 写入四章；
// 要点只取客户确认版差距分析与定稿方案，服务端重取；严格保护在客户现场完成，平台不起草。PPT 用交付件页“导出 PPT”。
const plain = (s) => String(s || "").replace(/D([1-8])/g, (_, n) => delivName(`D${n}`));

export default function ClosingReport({ code, strict, onChanged }) {
  const [v, setV] = useState(null);
  const [audience, setAudience] = useState("");
  const [minutes, setMinutes] = useState(30);
  const [avoid, setAvoid] = useState("");
  const [dr, setDr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const basis = useDraftBasis(code, "D8");   // issue 1898：依据齐前置

  useEffect(() => {
    if (strict) return undefined;
    let live = true;
    Promise.resolve().then(() => api.closingReport(code)).then((r) => {
      if (!live) return;
      setV(r);
      setMinutes(r.minutes);
      if (r.audience_candidates?.[0]?.value) setAudience(r.audience_candidates[0].value);
    }, (e) => live && setError(e.message));
    return () => { live = false; };
  }, [code, strict]);

  const topics = () => avoid.split(/[，,、\n]/).map((x) => x.trim()).filter(Boolean);
  async function run(fn) {
    setBusy(true);
    setError("");
    setMsg("");
    try { await fn(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  const draft = () => run(async () => setDr(await api.closingReportDraft(code, { audience, minutes: Number(minutes), avoid: topics() })));
  const write = () => run(async () => {
    const r = await api.closingReportWrite(code, { audience, minutes: Number(minutes), avoid: topics(),
      conclusion: dr.conclusion, qa: dr.qa.filter((x) => x.q.trim()) });
    setMsg(`已写入 ${r.written} 章${r.removed ? `，按回避话题剔除 ${r.removed} 条` : ""}；核对后用“导出 PPT”出汇报稿。`);
    await onChanged?.();
  });
  const setQa = (i, k, val) => setDr({ ...dr, qa: dr.qa.map((x, j) => (j === i ? { ...x, [k]: val } : x)) });

  if (strict) {
    return <section className="pnl pad" aria-label="结项汇报起草"><div className="sub">严格保护项目的结项汇报在客户现场完成，平台不起草；这里只放占位符版本。</div></section>;
  }
  return (
    <section className="pnl pad col g8" aria-label="结项汇报起草">
      <div className="row"><b>结项汇报 · 起草</b>
        {v && <span className="sub">可取要点：差距分析 {v.counts.gap} 条、方案与路线图 {v.counts.plan} 条 · 约 {dr?.pages ?? v.pages} 页</span>}</div>
      {v?.missing?.length > 0 && (
        <ul className="sub" aria-label="缺的来源">{v.missing.map((m) => <li key={m.code}>{plain(m.reason)}</li>)}</ul>
      )}
      <div className="row">
        <label className="sub">汇报对象
          <input className="inp" aria-label="汇报对象" list="cr-aud" maxLength={200} value={audience} onChange={(e) => setAudience(e.target.value)} />
        </label>
        <datalist id="cr-aud">{(v?.audience_candidates || []).map((a) => <option key={a.key} value={a.value}>{a.label}</option>)}</datalist>
        <label className="sub">时长（分钟）
          <input className="inp" type="number" min={5} max={180} aria-label="时长" value={minutes} onChange={(e) => setMinutes(e.target.value)} />
        </label>
        <label className="sub">回避话题（逗号分隔）
          <input className="inp" aria-label="回避话题" value={avoid} onChange={(e) => setAvoid(e.target.value)} />
        </label>
      </div>
      <div className="row">
        <AgentButton className="u-btn sm" disabled={busy || !v || (!v.counts.gap && !v.counts.plan)} basis={basis} onClick={draft}>{dr ? "重新起草" : "起草结论与预判问答"}</AgentButton>
        <span className="sub">结论先行；要点只取客户确认版，用语只用差距分析、符合性初判、整改建议。</span>
      </div>
      {dr && (
        <div className="col g6" aria-label="结项汇报草稿">
          {dr.demo && <div className="note-amber">模拟模型生成，仅供演示。</div>}
          <label className="sub">结论（人核改后写入）
            <textarea className="inp" aria-label="结论" rows={3} maxLength={4000} value={dr.conclusion} onChange={(e) => setDr({ ...dr, conclusion: e.target.value })} />
          </label>
          {dr.qa.map((x, i) => (
            <div key={i} className="row" aria-label={`预判问答 ${i + 1}`}>
              <input className="inp" aria-label={`问 ${i + 1}`} value={x.q} onChange={(e) => setQa(i, "q", e.target.value)} />
              <input className="inp" aria-label={`答 ${i + 1}`} value={x.a} onChange={(e) => setQa(i, "a", e.target.value)} />
            </div>
          ))}
          {dr.removed > 0 && <div className="sub">按回避话题已剔除 {dr.removed} 条。</div>}
          <div className="row"><button className="u-btn pri" disabled={busy || !dr.conclusion.trim()} onClick={write}>写入结项汇报四章</button></div>
        </div>
      )}
      {msg && <div className="ok-msg" role="status">{msg}</div>}
      {error && <div className="err" role="alert">{error}</div>}
    </section>
  );
}
