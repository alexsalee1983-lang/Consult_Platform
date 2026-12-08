// 左栏（五期 A51，示意 13）：全局导航与项目栏合成一栏。项目外是全局导航；进项目后全局导航收成顶部图标条
// （悬停或点图标弹出该组菜单），同一栏换成项目栏。选中块在条目间滑动；系统状态收成一行，点开看明细。
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { api } from "../api.js";
import { hasBusinessRole, hasRole, ROLE_NAMES, useAuth } from "../auth.jsx";
import { canSee } from "../visibility.js";
import { TODOS_EVENT } from "../cockpit/view.js";
import { systemPagesFor } from "../pages/SystemHub.jsx";
import { notifySplit } from "../tasks/view.js";
import Icon from "./Icon.jsx";
import ProjectRail from "./ProjectRail.jsx";

function statusText(v) {
  const s = String(v);
  if (s === "ok") return "正常";
  if (s === "configured") return "已接入";
  if (s.startsWith("demo")) return "演示模式";
  if (s.startsWith("not enabled")) return "未启用";
  return "异常";
}

function statusColor(v) {
  const s = String(v);
  if (s === "ok" || s === "configured") return "var(--ok)";
  if (s.startsWith("down")) return "var(--crim)";
  return "var(--tx3)";
}

const CHECKS = { database: "数据库", redis: "缓存", object_storage: "对象存储", worker: "后台任务", llm: "大模型", embedding: "向量服务" };

// 项目内页面：驾驶舱各页与顾问对话（调研助手全屏页不在这一栏里）
export function projectCode(pathname) {
  const m = pathname.match(/^\/(?:project|chat)\/([^/]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

// 全局导航按角色分组：业务角色看交付与知识，安全审计员只看审计日志；项目内页面由项目栏提供，这里不重复
function navGroups(user, todo) {
  const business = hasBusinessRole(user);
  const lead = hasRole(user, "project_lead");
  const delivery = lead || hasRole(user, "consultant");
  return [
    business && { key: "task", name: "任务", icon: "inbox", items: [{ to: "/my-tasks", icon: "inbox", label: "我的任务", badge: todo?.push || 0,
      hint: todo?.digest ? `其余 ${todo.digest} 件进每日汇总（08:30）` : "" }] },
    // 六期 A95（总成 2.1 角色表）：知识专家、知识管理员没有项目交付组；兼顾问或负责人时照常显示
    delivery && { key: "proj", name: "项目交付", cap: true, icon: "proj", items: [{ to: "/projects", icon: "proj", label: "我的项目" }] },
    business && lead && { key: "lead", name: "咨询业务负责人", cap: true, icon: "map", items: [
      { to: "/portfolio", icon: "map", label: "项目总览" },
      { to: "/deletions", icon: "trash", label: "资料删除" }] },
    // 六期 A95（总成决定 3、8 与 2.1 角色表）：知识中心左栏只留健康总览、投料箱；审批队列、专家工作台、认可卡等
    // 全部经“我的任务”的卡进入（路由与后端权限不变，旧地址仍可从任务卡打开）。
    // 六期 A170（54-v4）：健康总览全体业务角色只读；缺口与补齐给业务负责人、知识管理员、知识专家（见 visibility.js）
    business && { key: "kb", name: "知识中心", cap: true, icon: "search", items: [
      ...(canSee(user, "health") ? [{ to: "/kb/health", icon: "map", label: "健康总览" }] : []),
      ...(canSee(user, "gaps") ? [{ to: "/kb/gaps", icon: "search", label: "缺口与补齐" }] : []),
      { to: "/kb/intake", icon: "inbox", label: "投料箱" },
    ] },
    systemPagesFor(user).length > 0 && { key: "sys", name: "系统", icon: "audit", items: [{ to: "/system", icon: "audit", label: "运行与审计" }] },
    // 六期 A88：修改口令、规划与规则收进设置（路由不变），设置放左栏底部，所有角色都有
    { key: "set", name: "设置", icon: "gear", items: [{ to: "/settings", icon: "gear", label: "设置" }] },
  ].filter(Boolean);
}

const navCls = ({ isActive }) => (isActive ? "on" : undefined);

function Item({ it, i = 0 }) {
  return (
    <NavLink to={it.to} end={it.end} title={it.hint ? `${it.label} · ${it.hint}` : it.label} className={navCls} style={{ "--i": i }}>
      <Icon name={it.icon} />
      <span className="lbl">{it.label}</span>
      {it.badge > 0 && <span key={it.badge} className="n pop">{it.badge}</span>}
    </NavLink>
  );
}

// 项目内：全局导航收成一行图标，悬停或点击弹出该组菜单（菜单用 fixed 定位，不被左栏滚动区裁掉）
function Strip({ groups }) {
  const [open, setOpen] = useState(null);   // { key, top, left }
  const timer = useRef(0);
  const { pathname } = useLocation();
  useEffect(() => setOpen(null), [pathname]);
  useEffect(() => () => clearTimeout(timer.current), []);
  const show = (g, el) => {
    clearTimeout(timer.current);
    const r = el.getBoundingClientRect();
    setOpen({ key: g.key, top: r.top - 6, left: el.closest("aside").getBoundingClientRect().right + 8 });
  };
  const hide = () => { clearTimeout(timer.current); timer.current = setTimeout(() => setOpen(null), 220); };
  const g = groups.find((x) => x.key === open?.key);
  return (
    <>
      <div className="strip" role="toolbar" aria-label="全局导航" onKeyDown={(e) => e.key === "Escape" && setOpen(null)}>
        {groups.map((x, i) => (
          <button key={x.key} type="button" className={`gi${open?.key === x.key ? " hot" : ""}`} aria-label={x.name} title={x.name}
            aria-haspopup="menu" aria-expanded={open?.key === x.key} style={{ "--i": i }}
            onMouseEnter={(e) => show(x, e.currentTarget)} onMouseLeave={hide}
            onClick={(e) => (open?.key === x.key ? setOpen(null) : show(x, e.currentTarget))}>
            <Icon name={x.icon} />
            {x.items.some((it) => it.badge > 0) && <i className="dot" aria-hidden="true" />}
          </button>
        ))}
      </div>
      {g && (
        <div className="fly nav" role="menu" aria-label={g.name} style={{ top: open.top, left: open.left }}
          onMouseEnter={() => clearTimeout(timer.current)} onMouseLeave={hide}>
          <div className="cap nav-group">{g.name}</div>
          {g.items.map((it) => <Item key={it.label} it={it} />)}
        </div>
      )}
    </>
  );
}

export default function Sidebar() {
  const { user, logout } = useAuth();
  const { pathname } = useLocation();
  const code = projectCode(pathname);
  const [health, setHealth] = useState(null);
  const [sysOpen, setSysOpen] = useState(false);
  const business = hasBusinessRole(user);
  const [todo, setTodo] = useState(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {      // 驾驶舱里办完事后重新取数
    const f = () => setTick((t) => t + 1);
    window.addEventListener(TODOS_EVENT, f);
    return () => window.removeEventListener(TODOS_EVENT, f);
  }, []);
  useEffect(() => {      // 我的任务角标：本人能处理的待办数（与“我的任务”同一口径），换页时刷新
    if (!business) return;
    // 六期 C3：角标只算推送给本人的卡（默认今天必须与超时），其余进每日汇总
    api.myTasks().then((d) => setTodo(notifySplit(d.tasks, user?.prefs))).catch(() => setTodo(null));
  }, [business, pathname, tick, user?.prefs]);
  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth({ status: "down", checks: {} }));
  }, []);

  // 选中块：一块底色在条目之间滑动（项目栏与全局导航共用）；条目异步加载或展开收起时跟着重新定位
  const aside = useRef(null);
  const ind = useRef(null);
  const place = useCallback(() => {
    const a = aside.current, el = [...(a?.querySelectorAll("nav a.on") || [])].pop();
    if (!ind.current) return;
    if (!el) { ind.current.style.opacity = "0"; return; }
    const r = el.getBoundingClientRect(), s = a.getBoundingClientRect();
    Object.assign(ind.current.style, { opacity: "1", top: `${r.top - s.top + a.scrollTop}px`, left: `${r.left - s.left}px`, width: `${r.width}px`, height: `${r.height}px` });
  }, []);
  useLayoutEffect(() => {
    place();
    const t = setTimeout(place, 450);    // 等进场动画走完再对一次
    return () => clearTimeout(t);
  }, [pathname, code, place]);
  useEffect(() => {
    const a = aside.current;
    if (!a || typeof MutationObserver === "undefined") return undefined;
    let raf = 0;
    const later = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(place); };
    const mo = new MutationObserver(later);
    mo.observe(a, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });
    window.addEventListener("resize", later);
    return () => { mo.disconnect(); window.removeEventListener("resize", later); cancelAnimationFrame(raf); };
  }, [place]);

  const groups = navGroups(user, todo);
  const name = user?.displayName || user?.username || "";
  const ok = health?.status === "ok";
  let n = 0;

  return (
    <aside ref={aside} className="pnl side" aria-label="导航">
      <i ref={ind} className="nav-ind" aria-hidden="true" />
      <Link className="logo" to="/" aria-label="回到首页" title="回到首页">
        <div className="logo-mark">
          <svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" style={{ stroke: "var(--obs)" }} strokeWidth="2.4" strokeLinejoin="round">
            <path d="M12 2l8 3v6c0 5-3.4 9.3-8 11-4.6-1.7-8-6-8-11V5z" />
            <path d="M8.5 12l2.5 2.5 4.5-5" strokeLinecap="round" />
          </svg>
        </div>
        <div className="logo-t" style={{ lineHeight: 1.2 }}>
          <div style={{ fontWeight: 700, fontSize: "var(--fs-4)" }}>安全咨询专家平台</div>
          <div style={{ fontSize: "var(--fs-6)", letterSpacing: ".16em", color: "var(--tx3)" }}>ADVISORY · 内部</div>
        </div>
      </Link>

      {code && business ? (
        <div className="side-proj" key={`p:${code}`}>
          <Strip groups={groups} />
          <ProjectRail code={code} />
        </div>
      ) : (
        <nav className="nav" aria-label="交付导航" key="g">
          {groups.map((g) => [
            g.cap && <div key={`c:${g.key}`} className="cap nav-group" style={{ "--i": n++ }}>{g.name}</div>,
            ...g.items.map((it) => <Item key={it.label} it={it} i={n++} />),
          ])}
        </nav>
      )}

      <section className="sys" aria-label="系统状态">
        <button type="button" className="sys-hd" aria-expanded={sysOpen} onClick={() => setSysOpen((v) => !v)}>
          <span className={`live ${health ? (ok ? "ok" : "bad") : ""}`} aria-hidden="true" />
          <span>{health ? (ok ? "系统正常" : "系统异常") : "检查中"}</span>
          <span className="sub" style={{ marginLeft: "auto" }}>{sysOpen ? "收起" : "明细"}</span>
        </button>
        {sysOpen && health && Object.entries(health.checks || {}).map(([k, v]) => (
          <div key={k} className="sb sub">
            <span>{CHECKS[k] || k}</span>
            <span style={{ color: statusColor(v) }}>{statusText(v)}</span>
          </div>
        ))}
      </section>

      <div className="row me">
        <div aria-hidden="true" className="avatar">{name.slice(0, 1)}</div>
        <div className="who" style={{ lineHeight: 1.3, minWidth: 0, flex: 1 }}>
          <div style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{name}</div>
          <div className="sub">{(user?.roles || []).map((r) => ROLE_NAMES[r] || r).join("、") || user?.username}</div>
        </div>
        <button type="button" className="btn" style={{ height: 28, padding: "0 10px" }} onClick={logout}>退出</button>
      </div>
    </aside>
  );
}
