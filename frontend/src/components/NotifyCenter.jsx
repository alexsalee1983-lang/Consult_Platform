// 六期 A198（issue 1442）：通知中心。顶栏一个铃 + 未读数（经单一推送通道实时更新，不轮询），
// 点开列出推送给本人的待办卡（与左栏角标同口径：默认“今天必须”和超时，个人设置可改为每张卡都推），点卡进对应页面并记已读。
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { api } from "../api.js";
import { hasBusinessRole, isSysAdmin, useAuth } from "../auth.jsx";
import { localUnread, onChange, onUnread, TASKS } from "../push.js";
import Icon from "./Icon.jsx";

export default function NotifyCenter() {
  const { user } = useAuth();
  const show = hasBusinessRole(user) || isSysAdmin(user);
  const [n, setN] = useState(0);
  const [open, setOpen] = useState(false);
  const [d, setD] = useState(null);
  const [error, setError] = useState("");
  const box = useRef(null);
  const { pathname } = useLocation();

  useEffect(() => (show ? onUnread(setN) : undefined), [show]);
  useEffect(() => setOpen(false), [pathname]);
  const load = useCallback(() => api.notifications().then((x) => { setError(""); setD(x); localUnread(x.unread); })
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
  const readOne = (key) => { api.readNotifications([key]).then((r) => localUnread(r.unread)).catch(() => {}); };   // 可忽略：记已读失败不挡跳转，下次再标
  const label = n > 0 ? `通知，${n} 条未读` : "通知";

  return (
    <div className="ntf" ref={box} onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
      <button type="button" className="ntf-b" aria-haspopup="dialog" aria-expanded={open} aria-label={label} title={label}
        onClick={() => setOpen((v) => !v)}>
        <Icon name="bell" />
        {n > 0 && <span key={n} className="n pop">{n > 99 ? "99+" : n}</span>}
      </button>
      {open && (
        <div className="ntf-p" role="dialog" aria-label="通知中心">
          <div className="ntf-h">
            <b>通知</b><span className="sub">{n > 0 ? `${n} 条未读` : "都已读"}</span>
            <button type="button" className="u-btn sm ml-a" disabled={!n} onClick={readAll}>全部标为已读</button>
          </div>
          {error && <div className="err" role="alert">{error}</div>}
          {d && !d.items.length && <div className="empty">现在没有要你处理的通知</div>}
          {d?.items.length > 0 && (
            <ul className="ntf-l">
              {d.items.map((x) => (
                <li key={x.key} className={x.read ? undefined : "un"}>
                  <Link to={x.link} onClick={() => !x.read && readOne(x.key)}>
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
