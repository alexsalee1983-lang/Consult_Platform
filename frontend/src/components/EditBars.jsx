// issue 1731（总成 v3.5 附录 F.4）：全局底部撤销条（10 秒）与保存冲突条（409，不覆盖对方）。挂在 App 主区，各页只调 offerUndo。
import { useEffect, useRef, useState } from "react";
import { CONFLICT_EVENT, UNDO_EVENT } from "../undo.js";

const msgOf = (e) => (typeof e?.message === "string" && e.message) || "撤销失败";

export function UndoBar() {
  const [cur, setCur] = useState(null);   // { text, undo, commit, left }
  const [err, setErr] = useState("");
  const ref = useRef(null);
  useEffect(() => {
    let timer = null, tick = null;
    const stop = () => { clearTimeout(timer); clearInterval(tick); };
    const settle = () => {   // 到期或被顶替：提交延后的那一步
      const c = ref.current;
      ref.current = null;
      stop();
      if (c?.commit) Promise.resolve().then(c.commit).catch(() => {});   // 可忽略：提交失败由各页自己的 commit 报错
    };
    const onOffer = (e) => {
      settle();
      const c = { ...e.detail };
      ref.current = c;
      setErr("");
      setCur({ text: c.text, left: Math.ceil(c.ms / 1000) });
      const end = Date.now() + c.ms;
      timer = setTimeout(() => { settle(); setCur(null); }, c.ms);
      tick = setInterval(() => setCur((s) => (s ? { ...s, left: Math.max(0, Math.ceil((end - Date.now()) / 1000)) } : s)), 1000);
    };
    const onHide = () => settle();
    window.addEventListener(UNDO_EVENT, onOffer);
    window.addEventListener("pagehide", onHide);
    return () => {
      window.removeEventListener(UNDO_EVENT, onOffer);
      window.removeEventListener("pagehide", onHide);
      settle();
    };
  }, []);
  const undo = async () => {
    const c = ref.current;
    ref.current = null;
    setCur(null);
    if (!c?.undo) return;
    try { await c.undo(); } catch (e) { setErr(msgOf(e)); }
  };
  if (err) {
    return (
      <div className="undo-bar pnl" role="alert">
        <span className="err">{err}</span>
        <button type="button" className="u-btn sm" onClick={() => setErr("")}>关闭</button>
      </div>
    );
  }
  if (!cur) return null;
  return (
    <div className="undo-bar pnl" role="status" aria-label="撤销">
      <span>{cur.text}</span>
      <span className="sub">{cur.left} 秒内可撤销</span>
      <button type="button" className="u-btn sm pri" onClick={undo}>撤销</button>
    </div>
  );
}

export function ConflictBar({ reload = () => window.location.reload() }) {
  const [c, setC] = useState(null);
  const [more, setMore] = useState(false);
  useEffect(() => {
    const on = (e) => { setC(e.detail); setMore(false); };
    window.addEventListener(CONFLICT_EVENT, on);
    return () => window.removeEventListener(CONFLICT_EVENT, on);
  }, []);
  if (!c) return null;
  const who = c.by ? `${c.by}刚改了这条` : "别人刚改了这条";
  return (
    <div className="conflict-bar pnl pad" role="alert" aria-label="保存冲突">
      <div className="row wrap">
        <b>{who}</b>
        <span className="sub">{c.summary}</span>
        <span className="f1" />
        <button type="button" className="u-btn sm pri" onClick={reload}>重新载入</button>
        <button type="button" className="u-btn sm" aria-expanded={more} onClick={() => setMore(!more)}>查看对方改动</button>
        <button type="button" className="u-btn sm" onClick={() => setC(null)}>关闭</button>
      </div>
      {more && (
        <ul className="sub mt8" aria-label="对方改动">
          {c.current != null && <li>当前是第 {c.current} 次修改{c.base != null ? `，你基于第 ${c.base} 次` : ""}</li>}
          {c.at && <li>修改时间：{c.at}</li>}
          {c.fields.length > 0 && <li>对方改了：{c.fields.join("、")}</li>}
          <li>你的修改没有保存，也没有覆盖对方；仍留在页面上，可先复制，重新载入后合并再存。</li>
        </ul>
      )}
    </div>
  );
}
