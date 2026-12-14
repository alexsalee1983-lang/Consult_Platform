import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { delivName } from "../delivNames.js";

// 六期 #1149 D15：交付管理 › 异常处理“记录结论异议”（54-v4 xdispute）。
// 不加表（Ponytail）：存为该交付件的客户意见卡（五期 A28 client-feedback），后端已做机密级检测、
// 严格保护只收占位符版本、审计只记长度；顾问在交付件审阅里逐条“采纳进入修订稿 / 不采纳保留原文”。
const LEVELS = ["第 1 级 顾问与对接人", "第 2 级 专家复核", "第 3 级 交付总监"];

export default function ConclusionDispute({ p, openSignal = 0 }) {
  const ds = p.deliverables || [];
  const [open, setOpen] = useState(false);
  const [dcode, setDcode] = useState((ds.find((d) => d.code === "D4") || ds[0] || {}).code || "");
  const [what, setWhat] = useState("");
  const [said, setSaid] = useState("");
  const [proof, setProof] = useState("");
  const [level, setLevel] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const at = useRef(null);
  useEffect(() => {          // #1175 D15：页顶“记录结论异议”按钮展开表单并定位过来
    if (!openSignal || !ds.length) return;
    setOpen(true); setDone("");
    at.current?.scrollIntoView?.({ block: "center" });
  }, [openSignal]);   // eslint-disable-line react-hooks/exhaustive-deps

  async function submit() {
    setBusy(true);
    setError("");
    const text = [`结论异议（${LEVELS[level]}）`, `涉及结论：${what.trim()}`, `客户说法：${said.trim()}`,
      proof.trim() && `补充证据：${proof.trim()}`].filter(Boolean).join("\n");
    try {
      await api.clientFeedback(p.code, dcode, [{ section: null, text }]);
      setDone(`已记为客户意见（${delivName(dcode)}），在交付件审阅里处理：采纳进入修订稿，或不采纳保留原文。`);
      setOpen(false);
      setWhat(""); setSaid(""); setProof(""); setLevel(0);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section ref={at} className="pnl pad col g6" aria-label="结论异议">
      <div className="row">
        <button className="u-btn sm" disabled={!ds.length} onClick={() => { setOpen(true); setDone(""); }}>记录结论异议</button>
        <span className="sub">客户不认同某条结论时登记；处理留痕，结论不靠口头改。</span>
      </div>
      {open && (
        <div className="col g6" aria-label="结论异议表">
          <label className="sub">涉及交付件
            <select className="sm" aria-label="涉及交付件" value={dcode} onChange={(e) => setDcode(e.target.value)}>
              {ds.map((d) => <option key={d.code} value={d.code}>{delivName(d.code, d.title)}</option>)}
            </select>
          </label>
          <label className="sub">涉及结论（写差距项或章节，不写客户名称）
            <input className="inp" aria-label="涉及结论" maxLength={300} value={what} onChange={(e) => setWhat(e.target.value)} />
          </label>
          <label className="sub">客户说法
            <textarea className="inp" aria-label="客户说法" rows={3} maxLength={1500} value={said} onChange={(e) => setSaid(e.target.value)} />
          </label>
          <label className="sub">补充证据（说明客户补什么；文件走现场资料上传）
            <textarea className="inp" aria-label="补充证据" rows={2} maxLength={1000} value={proof} onChange={(e) => setProof(e.target.value)} />
          </label>
          <div className="row" role="group" aria-label="处理级别">
            <span className="sub">处理级别</span>
            {LEVELS.map((x, i) => <button key={x} className="u-btn sm" aria-pressed={level === i} onClick={() => setLevel(i)}>{x}</button>)}
          </div>
          <div className="note-amber">仍不一致时，报告保留该差距项并加“客户意见”栏列出双方说法；用语只用差距分析、符合性初判、整改建议。</div>
          <div className="row">
            <button className="u-btn pri" disabled={busy || !dcode || !what.trim() || !said.trim()} onClick={submit}>记为客户意见</button>
            <button className="u-btn" disabled={busy} onClick={() => { setOpen(false); setError(""); }}>取消</button>
          </div>
        </div>
      )}
      {done && <div className="ok-msg" role="status">{done}</div>}
      {error && <div className="err" role="alert">{error}</div>}
    </section>
  );
}
