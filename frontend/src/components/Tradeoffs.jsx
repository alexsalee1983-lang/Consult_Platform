import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import { EmptyState } from "./kit.jsx";

// 六期 A114 方案取舍（问答型，示意 36 ⑭）：先列已知约束（会议回流、定制项、决定记录），
// 逐题 Agent 给 2～3 个选项与利弊并标推荐；点选项先看对 D5 测算 / D6 制度清单 / D7 项目包的影响预览（不落库），
// 可写一句理由再选定。规则与出题见 backend/app/project/tradeoffs.py。
const TARGETS = [["D5", "D5 测算"], ["D6", "D6 制度清单"], ["D7", "D7 项目包"]];

function Question({ code, q, onDone }) {
  const [pick, setPick] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const chosen = q.options.find((o) => o.key === pick);
  async function choose() {
    setBusy(true);
    setError("");
    try {
      await api.tradeoffChoose(code, q.id, { choice: pick, reason: reason.trim() });
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <li className="card" aria-label={q.title}>
      <div>{q.title}</div>
      {q.reason && <div className="sub">推荐理由：{q.reason}</div>}
      <div style={{ display: "grid", gap: 6, marginTop: 6 }}>
        {q.options.map((o) => (
          <button key={o.key} className="btn sm" style={{ textAlign: "left" }} disabled={busy}
            aria-pressed={pick === o.key} onClick={() => setPick(pick === o.key ? "" : o.key)}>
            {o.key} {o.text}{q.recommendation === o.key && <> <span className="chip c-g">推荐</span></>}
            <div className="sub">利：{o.pros || "—"}　弊：{o.cons || "—"}</div>
          </button>
        ))}
      </div>
      {chosen && (
        <div style={{ display: "grid", gap: 6, marginTop: 6 }}>
          <ul className="lst" aria-label="影响预览">
            {TARGETS.filter(([t]) => chosen.impact[t]).map(([t, name]) => <li key={t} className="sub">{name}：{chosen.impact[t]}</li>)}
          </ul>
          <textarea aria-label="一句理由" rows={2} placeholder="可写一句理由（选填）" value={reason}
            onChange={(e) => setReason(e.target.value)} />
          <div><button className="btnp" disabled={busy} onClick={choose}>选定</button></div>
        </div>
      )}
      {error && <div className="sub" role="alert" style={{ color: "var(--crim)" }}>{error}</div>}
    </li>
  );
}

export default function Tradeoffs({ code }) {
  const [v, setV] = useState(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      setV(await api.tradeoffs(code));
    } catch {
      setV(null);
    }
  }, [code]);
  useEffect(() => { load(); }, [load]);
  if (!v) return null;
  const done = async () => { await load(); notifyTodos(); };
  const running = v.job.status === "queued" || v.job.status === "running";
  async function generate() {
    setError("");
    try {
      await api.tradeoffsGenerate(code);
      await load();
    } catch (e) {
      setError(e.message);
    }
  }
  return (
    <section className="pnl pad" aria-label="方案取舍" style={{ marginBottom: 12 }}>
      <div className="sb"><span className="cap">方案取舍 · <span className="mono">{v.questions.length}</span></span>
        <button className="btn sm" disabled={running} onClick={generate}>{running ? "Agent 出题中…" : "请 Agent 出题"}</button></div>
      <section aria-label="已知约束" style={{ marginTop: 10 }}>
        <div className="cap">已知约束</div>
        {v.constraints.length === 0 && <EmptyState title="还没有约束">启动会、中期汇报回流和访谈定下的约束会自动列在这里。</EmptyState>}
        <ul className="lst">
          {v.constraints.map((c, i) => (
            <li key={i} className="sb"><span><span className="chip c-n">{c.source}</span> {c.label}</span>
              <span className="sub">{c.pending ? <span className="chip c-a">待定</span> : c.value}</span></li>
          ))}
        </ul>
      </section>
      {v.questions.length > 0 && (
        <ul className="lst" style={{ marginTop: 10 }}>
          {v.questions.map((q) => <Question key={q.id} code={code} q={q} onDone={done} />)}
        </ul>
      )}
      {v.job.error && <div className="sub" role="alert" style={{ color: "var(--crim)" }}>出题失败：{v.job.error}</div>}
      {error && <div className="sub" role="alert" style={{ color: "var(--crim)" }}>{error}</div>}
      <details style={{ marginTop: 10 }}>
        <summary className="sub">已定 · {v.decided.length}</summary>
        <ul className="lst">
          {v.decided.map((d) => (
            <li key={d.id} className="sb"><span>{d.title}</span>
              <span className="sub">{d.choice} {d.option}{d.reason && `（${d.reason}）`}</span></li>
          ))}
        </ul>
      </details>
    </section>
  );
}
