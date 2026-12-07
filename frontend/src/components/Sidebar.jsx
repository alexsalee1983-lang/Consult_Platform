// 左栏（五期 A51 → 六期 A127 补 X15 统一外框，示意 49）：项目外是一级模块平铺、当前模块原位展开二级；
// 进项目后切为项目上下文——顶部一行紧凑全局入口（任务 · 对话 · 项目 · 知识）+ 项目切换下拉 + 项目导航。
// 品牌、面包屑、全局搜索、头像在顶栏（FrameBar）。选中块在条目间滑动；系统状态收成一行，点开看明细。
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { api } from "../api.js";
import { hasBusinessRole, hasRole, useAuth } from "../auth.jsx";
import { ADVISOR_OPEN } from "../cockpitDrawer.js";
import { TODOS_EVENT } from "../cockpit/view.js";
import { systemPagesFor } from "../pages/SystemHub.jsx";
import { actionableCount } from "../tasks/view.js";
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

// 统一外框（X15）：左栏一级按角色显示模块，进入模块后原位展开二级。
// 我的任务、顾问对话给业务角色；我的项目给顾问与负责人（负责人二级另有项目总览、资料删除）；知识中心二级 = 健康总览
// （负责人、知识管理员）· 投料箱，下钻各页从健康总览进；系统页给有系统页面的角色（示意 54 v4 改名“系统”）。设置在顶栏头像菜单（X16）。
export function navModules(user, todo = 0) {
  const business = hasBusinessRole(user);
  const lead = hasRole(user, "project_lead");
  const delivery = lead || hasRole(user, "consultant");
  const kb = [
    ...(lead || hasRole(user, "knowledge_admin") ? [{ to: "/kb/health", label: "健康总览" }] : []),
    { to: "/kb/intake", label: "投料箱" },
  ];
  return [
    business && { key: "task", label: "我的任务", to: "/my-tasks", icon: "inbox", badge: todo, at: /^\/my-tasks/ },
    business && { key: "chat", label: "顾问对话", to: "/advisor", icon: "chat", at: /^\/advisor/ },
    delivery && { key: "proj", label: "我的项目", to: "/projects", icon: "proj", at: /^\/(projects|portfolio|deletions)(\/|$)/,
      kids: lead ? [{ to: "/portfolio", label: "项目总览" }, { to: "/deletions", label: "资料删除" }] : [] },
    business && { key: "kb", label: "知识中心", to: kb[0].to, icon: "search", at: /^\/kb\//, kids: kb },
    systemPagesFor(user).length > 0 && { key: "sys", label: "系统", to: "/system", icon: "audit", at: /^\/(system|audit)(\/|$)/ },
  ].filter(Boolean);
}

// 本人可进的模块页（顶栏全局搜索用）
export function modulePages(user) {
  return navModules(user).flatMap((m) => [{ to: m.to, label: m.label }, ...(m.kids || []).filter((k) => k.to !== m.to)]);
}

const navCls = ({ isActive }) => (isActive ? "on" : undefined);

// 项目外：一级模块平铺，当前模块原位展开二级
function Modules({ mods, pathname }) {
  let i = 0;
  return (
    <nav className="nav" aria-label="模块导航" key="g">
      {mods.map((m) => {
        const here = m.at.test(pathname);
        return [
          <NavLink key={m.key} to={m.to} end className={({ isActive }) => (isActive && !m.kids?.some((k) => k.to === m.to) ? "on" : undefined)}
            aria-expanded={m.kids?.length ? here : undefined} style={{ "--i": i++ }}>
            <Icon name={m.icon} /><span className="lbl">{m.label}</span>
            {m.badge > 0 && <span key={m.badge} className="n pop">{m.badge}</span>}
          </NavLink>,
          ...(here ? m.kids || [] : []).map((k) => (
            <NavLink key={k.to} to={k.to} className={(a) => `m2${navCls(a) ? " on" : ""}`} style={{ "--i": i++ }}>
              <span className="lbl">{k.label}</span>
            </NavLink>
          )),
        ];
      })}
    </nav>
  );
}

// 项目内（X15 修订）：全局模块收成一行紧凑入口（任务 · 对话 · 项目 · 知识），顾问对话开本页右侧抽屉
function Quick({ mods }) {
  const by = Object.fromEntries(mods.map((m) => [m.key, m]));
  const short = { task: "任务", proj: "项目", kb: "知识" };
  return (
    <div className="gq" role="toolbar" aria-label="全局导航">
      {["task", "chat", "proj", "kb"].filter((k) => by[k]).map((k) => (k === "chat"
        ? <button key={k} type="button" title="顾问对话（右侧抽屉）" onClick={() => window.dispatchEvent(new Event(ADVISOR_OPEN))}>对话</button>
        : <Link key={k} to={by[k].to} title={by[k].label}>{short[k]}{by[k].badge > 0 && <i>{by[k].badge}</i>}</Link>))}
    </div>
  );
}

// 项目切换：下拉列出本人项目、全部项目、新建项目
function Switch({ code }) {
  const [open, setOpen] = useState(false);
  const [list, setList] = useState(null);
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);
  const toggle = () => {
    if (!open && list === null) api.projects().then(setList).catch(() => setList([]));
    setOpen((v) => !v);
  };
  return (
    <div className="pjs-w" onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
      <button type="button" className="pjs" aria-label="切换项目" aria-haspopup="menu" aria-expanded={open} onClick={toggle}>
        <span className="sub">项目</span><b className="mono">{code}</b><span className="sub" aria-hidden="true">▾</span>
      </button>
      {open && (
        <div className="pjm" role="menu" aria-label="切换项目">
          {(list || []).map((p) => (
            <Link key={p.code} role="menuitem" to={`/project/${encodeURIComponent(p.code)}`} className={p.code === code ? "on" : undefined}>
              <span className="mono">{p.code}</span><span className="sub">{p.service}</span>
            </Link>
          ))}
          <Link role="menuitem" to="/projects">全部项目 →</Link>
          <Link role="menuitem" to="/projects?new=1">＋ 新建项目</Link>
        </div>
      )}
    </div>
  );
}

export default function Sidebar() {
  const { user } = useAuth();
  const { pathname } = useLocation();
  const code = projectCode(pathname);
  const [health, setHealth] = useState(null);
  const [sysOpen, setSysOpen] = useState(false);
  const business = hasBusinessRole(user);
  const [todo, setTodo] = useState(0);
  const [tick, setTick] = useState(0);
  useEffect(() => {      // 驾驶舱里办完事后重新取数
    const f = () => setTick((t) => t + 1);
    window.addEventListener(TODOS_EVENT, f);
    return () => window.removeEventListener(TODOS_EVENT, f);
  }, []);
  useEffect(() => {      // 我的任务角标：本人能处理的待办数（与“我的任务”同一口径），换页时刷新
    if (!business) return;
    api.myTasks().then((d) => setTodo(actionableCount(d.tasks))).catch(() => setTodo(0));
  }, [business, pathname, tick]);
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

  const mods = navModules(user, todo);
  const ok = health?.status === "ok";

  return (
    <aside ref={aside} className="pnl side" aria-label="导航">
      <i ref={ind} className="nav-ind" aria-hidden="true" />
      {code && business ? (
        <div className="side-proj" key={`p:${code}`}>
          <Quick mods={mods} />
          <Switch code={code} />
          <ProjectRail code={code} />
        </div>
      ) : <Modules mods={mods} pathname={pathname} />}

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

    </aside>
  );
}
