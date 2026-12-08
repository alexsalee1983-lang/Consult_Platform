import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { api } from "../api.js";
import { Loading, TopBar } from "../components/common.jsx";

// #696：萃取题与候选做法（四期 F4 萃取问题、五期 B46 静默萃取）。“我的任务”里的萃取题卡点进来，?q= 定位到那道题。
// 候选做法一键认可（原样投料进公司做法确认）；要改就写进回答再交；不认就跳过。回答过机密级检测，规则以后端为准。
function Question({ q, focus, onDone }) {
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const run = async (fn, outcome) => {
    setBusy(true);
    setErr("");
    try {
      await fn();
      onDone(q.id, outcome);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="pnl pad" aria-label={q.topic} style={{ gap: 8, outline: focus ? "1px solid var(--cyan)" : undefined }}>
      <div className="sb">
        <h2 className="h2">{q.signal_name}：{q.topic}</h2>
        <span className="sub mono">{q.projects} 个项目 · {q.count} 次{q.due_at ? ` · 到期 ${String(q.due_at).slice(0, 10)}` : ""}</span>
      </div>
      <div style={{ whiteSpace: "pre-wrap" }}>{q.question}</div>
      {q.candidate && <pre className="pnl pad" style={{ whiteSpace: "pre-wrap", margin: 0 }} aria-label="候选做法">{q.candidate}</pre>}
      <textarea className="inp" rows={3} maxLength={4000} value={body} onChange={(e) => setBody(e.target.value)}
        placeholder={q.candidate ? "要改就写改后的做法（勿写客户原文）" : "写一句你的经验（勿写客户原文）"} />
      <div className="row" style={{ gap: 6 }}>
        {q.candidate && (
          <button type="button" className="btnp sm" disabled={busy} onClick={() => run(() => api.extractionEndorse(q.id), "已认可")}>一键认可</button>
        )}
        <button type="button" className={q.candidate ? "btn sm" : "btnp sm"} disabled={busy || !body.trim()}
          onClick={() => run(() => api.extractionAnswer(q.id, body.trim()), "已交")}>{q.candidate ? "改后交上去" : "交上去"}</button>
        <button type="button" className="btn sm" disabled={busy} onClick={() => run(() => api.extractionSkip(q.id), "已跳过")}>
          {q.candidate ? "不认可，跳过" : "跳过"}</button>
      </div>
      {err && <div className="err" role="alert">{err}</div>}
    </section>
  );
}

export default function KbExtraction() {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [done, setDone] = useState([]);
  const [params] = useSearchParams();
  const focus = Number(params.get("q")) || 0;
  const navigate = useNavigate();
  const load = useCallback(() => { api.extractionQuestions().then(setD).catch(setError); }, []);
  useEffect(load, [load]);
  if (!d) return <Loading error={error} />;
  const finished = (id, outcome) => {
    // 六期 A156（走查 EX3）：从任务卡单题进来的，这道题办完回我的任务并提示已收
    if (focus && id === focus) return navigate("/my-tasks", { state: { notice: "已收 1 张" } });
    setDone([...done, `#${id} ${outcome}`]);
    setD({ ...d, questions: d.questions.filter((x) => x.id !== id) });
  };
  const qs = [...d.questions.filter((x) => x.id === focus), ...d.questions.filter((x) => x.id !== focus)];
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
      <TopBar cap="认可后进公司做法确认，写稿时优先用" title="萃取题与候选做法" />
      <div className="row" style={{ gap: 6 }}><Link className="btn sm" to="/my-tasks">回我的任务</Link>
        <span className="sub">每人每周最多 {d.weekly_cap} 题。</span>
        {focus > 0 && !qs.some((x) => x.id === focus) && <span className="sub">这道题已处理或不是派给你的。</span>}</div>
      {done.length > 0 && <div className="sub">刚处理的：{done.join("，")}</div>}
      {qs.length ? qs.map((q) => <Question key={q.id} q={q} focus={q.id === focus} onDone={finished} />)
        : <section className="pnl pad sub">没有派给你的萃取题。</section>}
    </div>
  );
}
