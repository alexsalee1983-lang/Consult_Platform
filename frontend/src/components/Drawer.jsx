// 右侧抽屉（四期 A25②）：轻操作就地办完，重操作跳整页。用浏览器原生 <dialog open>，Esc 或 ✕ 关闭；
// 底部“查看全部”跳到对应子页面。
// 六期 A200（issue 1444）焦点管理：打开时焦点进抽屉（正文第一个可操作控件，没有就落到 ✕），Tab 在抽屉内循环，
// Esc 关闭，关闭后焦点回到打开前所在的控件。
import { useEffect, useRef } from "react";
import RelLink from "./RelLink.jsx";

export const FOCUSABLE = "a[href], button:not([disabled]), input:not([disabled]):not([type=hidden]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex='-1'])";

export function focusables(box) {
  return box ? [...box.querySelectorAll(FOCUSABLE)] : [];
}

export default function Drawer({ title, onClose, more, children }) {
  const box = useRef(null);
  const close = useRef(onClose);
  close.current = onClose;

  useEffect(() => {
    const back = document.activeElement;
    const el = box.current;
    const first = el?.querySelector(`.drawer-body :is(${FOCUSABLE})`) || focusables(el)[0] || el;
    first?.focus?.();
    const key = (e) => {
      if (e.key === "Escape") { close.current(); return; }
      if (e.key !== "Tab" || !el) return;
      const list = focusables(el);
      if (!list.length) return;
      const [a, z] = [list[0], list[list.length - 1]];
      const inside = el.contains(document.activeElement);
      if (e.shiftKey && (document.activeElement === a || !inside)) { e.preventDefault(); z.focus(); }
      else if (!e.shiftKey && (document.activeElement === z || !inside)) { e.preventDefault(); a.focus(); }
    };
    document.addEventListener("keydown", key);
    return () => {
      document.removeEventListener("keydown", key);
      if (back && back !== document.body && back.isConnected && typeof back.focus === "function") back.focus();
    };
  }, []);

  return (
    <dialog open ref={box} tabIndex={-1} className="drawer pnl pad" aria-label={title}>
      <div className="sb">
        <h2 className="h2">{title}</h2>
        <button type="button" className="u-btn sm" aria-label="关闭" onClick={onClose}>✕</button>
      </div>
      <div className="drawer-body">{children}</div>
      {more && <div><RelLink to={more.to} onClick={onClose}>{more.label}</RelLink></div>}
    </dialog>
  );
}
