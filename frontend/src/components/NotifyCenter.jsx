// 六期 A198（issue 1442）：通知中心。顶栏一个铃 + 未读数（经单一推送通道实时更新，不轮询），
// 点开列出推送给本人的待办卡（与左栏角标同口径：默认“今天必须”和超时，个人设置可改为每张卡都推），点卡进对应页面并记已读。
// 总成附录 F.6（issue 1732）：未读数增加时弹提示条，勿扰时段只累计计数不弹；列表按同类合并显示（quiet.js）。
// issue 1822：是否勿扰读服务端（随未读数推来，或通知列表的 quiet），个人时段存个人设置。
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { api } from "../api.js";
import { hasBusinessRole, isSysAdmin, useAuth } from "../auth.jsx";
import { localUnread, onChange, onUnread, TASKS } from "../push.js";
import { isQuiet, mergeNotes } from "../quiet.js";
import Icon from "./Icon.jsx";

export default function NotifyCenter() {
  const { user } = useAuth();
  const show = hasBusinessRole(user) || isSysAdmin(user);
  const [n, setN] = useState(0);
  const [open, setOpen] = useState(false);
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const [toast, setToast] = useState(0);   // 本次新增条数；0 = 不弹
  const [quiet, setQuiet] = useState(false);
  const box = useRef(null);
  const last = useRef(null);
  const { pathname } = useLocation();

  const prefs = useRef(user?.prefs);
  prefs.current = user?.prefs;
  useEffect(() => (show ? onUnread((v, server) => {
    const q = isQuiet(server, prefs.current);
    setQuiet(q);
    if (last.current !== null && v > last.current && !q) setToast(v - last.current);
    last.current = v;
    setN(v);
  }) : undefined), [show]);
  useEffect(() => {
    if (!toast) return undefined;
    const t = setTimeout(() => setToast(0), 6000);
    return () => clearTimeout(t);
  }, [toast]);
  useEffect(() => setOpen(false), [pathname]);
  const load = useCallback(() => api.notifications().then((x) => {
    setError(""); setD(x); localUnread(x.unread, typeof x.quiet === "boolean" ? x.quiet : undefined);
  })
    .catch((e) => setError(e.message || "通知没取到")), []);
  useEffect(() => {
    if (!open) return undefined;
    load();
    const off = onChange([TASKS, "users"], load);
    const away = (e) => { if (!box.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => { off(); document.removeEventListener("mousedown", away); };
  }, [open, load]);

  if (!show) return null;
  const readAll = () => api.readNotifications().then((r) => { localUnread(r.unread); return load(); }).catch((e) => setError(e.message));
  const readOne = (keys) => { api.readNotifications(keys).then((r) => localUnread(r.unread)).catch(() => {}); };   // 可忽略：记已读失败不挡跳转，下次再标
  const label = n > 0 ? `通知，${n} 条未读` : "通知";

  return (
    <div className="ntf" ref={box} onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
      <button type="button" className="ntf-b" aria-haspopup="dialog" aria-expanded={open} aria-label={label} title={label}
        onClick={() => setOpen((v) => !v)}>
        <Icon name="bell" />
        {n > 0 && <span key={n} className={quiet ? "n" : "n pop"}>{n > 99 ? "99+" : n}</span>}
      </button>
      {toast > 0 && !open && (
        <button type="button" className="ntf-t" role="status" onClick={() => { setToast(0); setOpen(true); }}>有 {toast} 条新通知，点开看</button>
      )}
      {open && (
        <div className="ntf-p" role="dialog" aria-label="通知中心">
          <div className="ntf-h">
            <b>通知</b><span className="sub">要你动手的才提醒 · {n > 0 ? `${n} 条未读` : "都已读"}{quiet ? " · 勿扰中" : ""}</span>
            <button type="button" className="u-btn sm ml-a" disabled={!n} onClick={readAll}>全部标为已读</button>
          </div>
          {error && <div className="err" role="alert">{error}</div>}
          {d && !d.items.length && <div className="empty">现在没有要你处理的通知</div>}
          {d?.items.length > 0 && (
            <ul className="ntf-l">
              {mergeNotes(d.items).map((x) => (
                <li key={x.key} className={x.read ? undefined : "un"}>
                  <Link to={x.link} onClick={() => !x.read && readOne(x.keys)}>
                    {x.project_code && <span className="sub">{x.project_code} · </span>}{x.title}
                  </Link>
                </li>
              ))}
            </ul>
          )}
          <div className="ntf-f"><Link to="/my-tasks">在我的任务里看全部</Link></div>
        </div>
      )}
    </div>
  );
}
