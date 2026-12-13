// 六期 A159（#962 ConfirmDialog）：替换浏览器原生 window.confirm / prompt。原生 <dialog>，暗色，不加依赖。
// 用法：if (!(await askConfirm({ title: "撤下 C-01？", risk: "内容立即清空，不能恢复。" }))) return;
// 必填理由：const r = await askConfirm({ title: "下线这个版本？", reason: "下线原因" }); if (r) api.retire(r);
// 输入代号才可确认：askConfirm({ title: "删除项目？", risk: "…", code: "BANK-A-2026" })
// 返回：取消为 false；确认时有理由框返回理由文字，否则返回 true。
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";

export function ConfirmDialog({ title, risk, reason, code, okText = "确认", onDone }) {
  const [text, setText] = useState("");
  const [typed, setTyped] = useState("");
  const ref = useRef(null);
  useEffect(() => {
    const d = ref.current;
    if (d && typeof d.showModal === "function" && !d.open) d.showModal();
  }, []);
  const reasonOk = !reason || text.trim().length >= 2;
  const codeOk = !code || typed.trim() === code;
  const ok = () => reasonOk && codeOk && onDone(reason ? text.trim() : true);
  return (
    <dialog ref={ref} open className="confirm-dlg pnl pad" aria-label={title}
      onCancel={(e) => { e.preventDefault(); onDone(false); }}>
      <h2 className="h2">{title}</h2>
      {risk && <p className="err" role="note">{risk}</p>}
      {reason && (
        <label className="col">
          <span className="sub">{reason}（必填，至少 2 个字）</span>
          <textarea className="inp" rows={3} aria-label={reason} value={text} autoFocus
            onChange={(e) => setText(e.target.value)} />
        </label>
      )}
      {code && (
        <label className="col">
          <span className="sub">输入 <b>{code}</b> 才能确认</span>
          <input className="inp" aria-label="输入代号确认" value={typed} onChange={(e) => setTyped(e.target.value)} />
        </label>
      )}
      <div className="row" style={{ justifyContent: "flex-end" }}>
        <button type="button" className="u-btn" onClick={() => onDone(false)}>取消</button>
        <button type="button" className="u-btn confirm-ok" disabled={!reasonOk || !codeOk} onClick={ok}>{okText}</button>
      </div>
    </dialog>
  );
}

// 命令式调用：挂到 body 上，关闭后卸载；opts 可直接传一句话
export function askConfirm(opts) {
  const o = typeof opts === "string" ? { title: opts } : opts;
  return new Promise((resolve) => {
    const host = document.createElement("div");
    document.body.appendChild(host);
    const root = createRoot(host);
    const done = (v) => {
      resolve(v);
      queueMicrotask(() => { root.unmount(); host.remove(); });
    };
    root.render(<ConfirmDialog {...o} onDone={done} />);
  });
}
