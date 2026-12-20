// issue 1762（总成附录 F.5 全局）：? 快捷键表、/ 聚焦本页搜索、G 然后 T / P / K 跳转；输入框内不触发。
// Ctrl K 在 GlobalSearch，Esc 由抽屉（Drawer）、确认框（ConfirmDialog）和本快捷键表各自处理。
import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { GO_TO, GO_WINDOW_MS, isTyping, KEYS, plainKey } from "../hotkeys.js";

// 本页搜索：页面里标了 data-page-search 的优先，其次正文里第一个搜索框；都没有就落到顶栏全局搜索
export function pageSearch(doc = document) {
  return doc.querySelector("[data-page-search]")
    || doc.querySelector("main input[type=search]:not(.gsrch)")
    || doc.querySelector("input.gsrch");
}

export function KeyTable({ onClose }) {
  const ref = useRef(null);
  useEffect(() => {
    const d = ref.current;
    if (d && typeof d.showModal === "function" && !d.open) d.showModal();
    d?.querySelector("button")?.focus();
  }, []);
  return (
    <dialog ref={ref} open className="confirm-dlg pnl pad" aria-label="快捷键表"
      onCancel={(e) => { e.preventDefault(); onClose(); }}
      onKeyDown={(e) => { if (e.key === "Escape") { e.preventDefault(); onClose(); } }}>
      <div className="sb">
        <h2 className="h2">快捷键</h2>
        <button type="button" className="u-btn sm" aria-label="关闭" onClick={onClose}>✕</button>
      </div>
      <dl className="acct-keys sub" aria-label="快捷键">
        {KEYS.map(([k, v]) => [<dt key={`k:${k}`}><kbd>{k}</kbd></dt>, <dd key={`v:${k}`}>{v}</dd>])}
      </dl>
      <p className="sub">记录台、陪填、收工确认的键位在各自页面里显示。</p>
    </dialog>
  );
}

export default function GlobalKeys() {
  const nav = useNavigate();
  const [help, setHelp] = useState(false);
  const goAt = useRef(0);
  const here = useRef("");
  here.current = useLocation().pathname;
  useEffect(() => {
    const onKey = (e) => {
      if (e.defaultPrevented || isTyping(e.target) || !plainKey(e)) return;
      const k = String(e.key || "").toLowerCase();
      if (goAt.current && Date.now() - goAt.current < GO_WINDOW_MS && GO_TO[k]) {
        goAt.current = 0;
        e.preventDefault();
        nav(GO_TO[k]);
        return;
      }
      goAt.current = 0;
      if (e.key === "?") { e.preventDefault(); setHelp(true); return; }
      if (e.key === "/" && here.current !== "/my-tasks") {   // 我的任务页“/”是问顾问助手（issue 1406），让给它
        const box = pageSearch();
        if (box) { e.preventDefault(); box.focus(); }
        return;
      }
      if (k === "g" && !e.shiftKey) goAt.current = Date.now();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [nav]);
  return help ? <KeyTable onClose={() => setHelp(false)} /> : null;
}
