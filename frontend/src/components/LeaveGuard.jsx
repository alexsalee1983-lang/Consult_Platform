// 六期 A184（issue 1425，走查 BS02）：未保存离开提示。BrowserRouter 没有 useBlocker，这里自己守：
// 1) 关闭 / 刷新标签页：beforeunload；2) 站内链接（<a>，含 <Link>）：捕获阶段拦下，确认后再用 navigate 跳转。
// 是否“有未保存”由 useDraft 等登记到 resilience.js 的未保存表。
import { useEffect } from "react";
import { useNavigate } from "react-router";
import { LEAVE_TEXT, clearDirty, hasDirty, shouldIntercept } from "../resilience.js";
import { askConfirm } from "./ConfirmDialog.jsx";

export default function LeaveGuard() {
  const navigate = useNavigate();
  useEffect(() => {
    const onUnload = (e) => {
      if (!hasDirty()) return undefined;
      e.preventDefault();
      e.returnValue = "";
      return "";
    };
    const onClick = (e) => {
      if (!hasDirty()) return;
      const a = e.target?.closest?.("a[href]");
      if (!shouldIntercept(e, a, window.location)) return;
      e.preventDefault();
      e.stopPropagation();
      const to = new URL(a.href, window.location.href);
      askConfirm({ title: "离开这一页？", risk: LEAVE_TEXT, okText: "离开" }).then((ok) => {
        if (!ok) return;
        clearDirty();
        navigate(to.pathname + to.search + to.hash);
      });
    };
    window.addEventListener("beforeunload", onUnload);
    document.addEventListener("click", onClick, true);
    return () => { window.removeEventListener("beforeunload", onUnload); document.removeEventListener("click", onClick, true); };
  }, [navigate]);
  return null;
}
