// 六期 去老代码⑤（#923，54-v4：补经验 = 专家任务卡，无独立萃取页）：萃取题与候选做法在“我的任务”就地办。
// 原 /kb/extraction 页（#696、四期 F4、五期 B46）并入本抽屉：候选做法一键认可（原样投料进公司做法确认）；
// 要改就写进回答再交；不认就跳过。回答过机密级检测，规则以后端为准。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "./common.jsx";
import Drawer from "./Drawer.jsx";
import { bjDay } from "../localDate.js";

export default function ExtractionDrawer({ id, onClose, onDone }) {
  const [d, setD] = useState(null);
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  useEffect(() => { api.extractionQuestions().then(setD).catch((e) => setErr(e.message)); }, [id]);
  const q = d?.questions.find((x) => x.id === id);
  const run = async (fn) => {
    setBusy(true);
    setErr("");
    try {
      await fn();
      onClose();
      onDone();
    } catch (e) {
      setErr(e.message);
      setBusy(false);
    }
  };
  return (
    <Drawer title={q?.candidate ? "认可候选做法" : "补经验"} onClose={onClose}>
      {!d ? <div className="sub">{err || <Loading inline />}</div> : !q ? <div className="sub">这道题已处理或不是派给你的。</div> : <>
        <div>{q.signal_name}：{q.topic}</div>
        <div className="sub mono">{q.projects} 个项目 · {q.count} 次{q.due_at ? ` · 到期 ${bjDay(q.due_at)}` : ""}</div>
        <div className="mt8 prew">{q.question}</div>
        {q.candidate && <>
          <div className="cap mt12">候选做法（Agent 已起草）</div>
          <pre className="sub prew" aria-label="候选做法">{q.candidate}</pre>
        </>}
        <textarea aria-label="经验做法" className="inp w100 mt8" rows={4} maxLength={4000} value={body} onChange={(e) => setBody(e.target.value)}
          placeholder={q.candidate ? "要改就写改后的做法（勿写客户原文）" : "写一句你的经验（勿写客户原文）"} />
        <div className="row g6 mt8">
          {q.candidate && (
            <button type="button" className="u-btn pri sm" disabled={busy} onClick={() => run(() => api.extractionEndorse(q.id))}>一键认可</button>
          )}
          <button type="button" className={q.candidate ? "u-btn sm" : "u-btn pri sm"} disabled={busy || !body.trim()}
            onClick={() => run(() => api.extractionAnswer(q.id, body.trim()))}>{q.candidate ? "改后交上去" : "交上去"}</button>
          <button type="button" className="u-btn sm" disabled={busy} onClick={() => run(() => api.extractionSkip(q.id))}>
            {q.candidate ? "不认可，跳过" : "跳过"}</button>
        </div>
        <div className="sub mt8">认可后进公司做法确认，写稿时优先用；每人每周最多 {d.weekly_cap} 题。</div>
      </>}
      {err && d && <div className="err" role="alert">{err}</div>}
    </Drawer>
  );
}
