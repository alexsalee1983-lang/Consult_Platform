import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import { RelLink, StatusChip } from "./kit.jsx";
import { LoadFail } from "./common.jsx";

// 六期 A110 访谈后补充（问答型，示意 35）：只问访谈后才知道的——矛盾定案、口径敏感点、低置信确认、启动会待定项。
// 逐题给证据编号与选项，点选即定；“改为…”“改口径”须写内容；再补证进催收。定过的进决定记录，默认折叠。
// 规则与出题见 backend/app/project/post_interview.py；没有题目也没有记录时不占位。
const NEEDS_TEXT = new Set(["change", "edit"]);

function Question({ code, q, onDone }) {
  const [pick, setPick] = useState("");
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function send(choice, v = "") {
    setBusy(true);
    setError("");
    try {
      await api.postInterviewAnswer(code, q.id, { choice, value: v });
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
      {q.detail && <div className="sub">{q.detail}</div>}
      <div className="row" style={{ gap: 6, marginTop: 4, flexWrap: "wrap" }}>
        {q.evidence.map((e) => <span key={e} className="u-chip c-n mono">{e}</span>)}
      </div>
      <div className="row g6 mt6 wrap">
        {q.options.map((o) => (
          <button key={o.key} className="u-btn sm" disabled={busy} aria-pressed={pick === o.key}
            onClick={() => (NEEDS_TEXT.has(o.key) ? setPick(pick === o.key ? "" : o.key) : send(o.key))}>{o.text}</button>
        ))}
      </div>
      {NEEDS_TEXT.has(pick) && (
        <div style={{ display: "grid", gap: 6, marginTop: 6 }}>
          <textarea aria-label="改后的内容" rows={2} value={value} onChange={(e) => setValue(e.target.value)} />
          <div><button className="u-btn pri" disabled={busy || !value.trim()} onClick={() => send(pick, value.trim())}>提交</button></div>
        </div>
      )}
      {error && <div className="sub err" role="alert">{error}</div>}
    </li>
  );
}

export default function PostInterview({ code }) {
  const [v, setV] = useState(null);
  const [bad, setBad] = useState(false);   // issue 1328 走查：取数失败给错误态和重试，不静默消失
  const load = useCallback(async () => {
    try {
      setV(await api.postInterview(code));
      setBad(false);
    } catch {
      setV(null);
      setBad(true);
    }
  }, [code]);
  useEffect(() => { load(); }, [load]);
  if (bad) return <LoadFail what="访谈后补充" onRetry={load} />;
  if (!v || (v.questions.length === 0 && v.history.length === 0)) return null;
  const done = async () => { await load(); notifyTodos(); };
  const kinds = [...new Map(v.questions.map((q) => [q.kind, q.kind_name])).entries()];
  return (
    <section className="pnl pad" aria-label="访谈后补充" style={{ marginBottom: 12 }}>
      <div className="sb"><span className="cap">访谈后补充 · <span className="mono">{v.open}</span></span>
        <span className="row g6"><span className="sub">只问访谈后才知道的，逐题点选，结果写进事实清单</span>
          <StatusChip tone={v.questions.length ? "warn" : "ok"}>已答 {v.history.length} / {v.history.length + v.questions.length}</StatusChip>
          <RelLink to={`/project/${encodeURIComponent(code)}/n3-facts`}>去事实清单</RelLink></span></div>
      {kinds.map(([k, name]) => (
        <section key={k} aria-label={name} className="mt10">
          <div className="cap">{name}</div>
          <ul className="lst">{v.questions.filter((q) => q.kind === k).map((q) => <Question key={q.id} code={code} q={q} onDone={done} />)}</ul>
        </section>
      ))}
      {v.questions.length === 0 && <div className="sub">访谈后补充都定完了</div>}
      <details className="mt10">
        <summary className="sub">决定记录 · {v.history.length}</summary>
        <ul className="lst">
          {v.history.map((h) => (
            <li key={h.id} className="sb"><span><span className="u-chip c-n">{h.kind}</span> {h.title}</span>
              <span className="sub">{h.resolution || h.choice}</span></li>
          ))}
        </ul>
      </details>
    </section>
  );
}
