// 左栏（五期 A51，示意 13；六期 A139 左栏 v3 五块，示意 52，分组见 nav.js）：全局导航与项目栏合成一栏。项目外是全局导航；进项目后全局导航收成顶部图标条
// （悬停或点图标弹出该组菜单），同一栏换成项目栏。选中块在条目间滑动；系统状态收成一行，点开看明细。
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { api } from "../api.js";
import { hoverPrefetch } from "../speed.js";   // 六期 A250 悬停预取
import { hasBusinessRole, isSysAdmin, useAuth } from "../auth.jsx";
import { TODOS_EVENT } from "../cockpit/view.js";
import { navActive, navGroups } from "../nav.js";
import { onChange, TASKS } from "../push.js";
import { keepActing } from "../proxy.js";
import { notifySplit } from "../tasks/view.js";
import { canSee } from "../visibility.js";
import AccountMenu from "./AccountMenu.jsx";
import { PROJECT_GONE } from "./common.jsx";
import Icon from "./Icon.jsx";
import { LogoTile, Wordmark } from "./Logo.jsx";
import ProjectRail from "./ProjectRail.jsx";

const FOLD_KEY = "cp.sideMini";

// issue 2556（负责人 01-01 试用）：“down: 原因”不再只显示“异常”，副文案给原因类别，悬停看后端原文（后端只给 HTTP 码、异常类名、模型名，不含密钥）
const DOWN_KINDS = [
  [/\b40[13]\b/, "鉴权被拒"], [/\b402\b/, "欠费或额度用尽"], [/timeout|超时/i, "超时"], [/connect|连不上|连接/i, "连不上服务"],
  [/没有|写错|配置有误|不存在/, "配置不符"], [/被拒绝/, "请求被拒绝"], [/\bHTTP \d+/, "服务返回错误"],
];
export function downReason(v) {
  const s = String(v).replace(/^down:\s*/, "");
  const kind = (DOWN_KINDS.find(([re]) => re.test(s)) || [null, "其他"])[1];
  const code = s.match(/\bHTTP (\d{3})\b/)?.[1];
  return `${/最近一次/.test(s) ? "最近一次调用失败，" : ""}${kind}${code ? `（HTTP ${code}）` : ""}`;
}

export function statusText(v) {
  const s = String(v);
  if (s === "ok") return "正常";
  if (s === "configured") return "已接入";
  if (s.startsWith("demo")) return "演示模式";
  if (s.startsWith("not enabled")) return "未启用";
  if (s.startsWith("warn")) return "告警";
  if (s.startsWith("down")) return `异常 · ${downReason(s)}`;
  return "异常";
}

function statusCls(v) {
  const s = String(v);
  if (s === "ok" || s === "configured") return "tx-ok";
  if (s.startsWith("down")) return "tx-r";
  if (s.startsWith("warn")) return "tx-a";
  return "tx-3";
}

const CHECKS = { database: "数据库", kb_database: "知识区数据库", redis: "缓存", object_storage: "对象存储", worker: "后台任务", llm: "大模型", embedding: "向量服务", rerank: "重排服务", review_family: "审核模型家族" };

// 项目内页面：驾驶舱各页与顾问对话（调研助手全屏页不在这一栏里）
export function projectCode(pathname) {
  const m = pathname.match(/^\/(?:project|chat)\/([^/]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

// #1198：高亮按 navActive 判（含页签地址），进系统块第二个及以后页签时左栏不丢高亮
function Item({ it, i = 0, all }) {
  const { pathname } = useLocation();
  const on = navActive(it, pathname, all);
  return (
    <NavLink to={it.to} end={it.end} title={it.hint ? `${it.label} · ${it.hint}` : it.label} className={on ? "on" : undefined}
      aria-current={on ? "page" : undefined} style={{ "--i": i }} {...hoverPrefetch(it.to)}>
      <Icon name={it.icon} />
      <span className="lbl">{it.label}</span>
      {it.badge > 0 && <span key={it.badge} className="n pop">{it.badge}</span>}
    </NavLink>
  );
}

// 项目内：全局导航收成一行图标，悬停或点击弹出该组菜单（菜单用 fixed 定位，不被左栏滚动区裁掉）；
// 当前页所在的组常亮（六期 A124）：项目页属于“我的项目”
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
          <button key={x.key} type="button" className={`gi${open?.key === x.key ? " hot" : ""}${x.key === "proj" ? " cur" : ""}`} aria-current={x.key === "proj" ? "true" : undefined} aria-label={x.name} title={x.name}
            aria-haspopup="menu" aria-expanded={open?.key === x.key} style={{ "--i": i }}
            onMouseEnter={(e) => show(x, e.currentTarget)} onMouseLeave={hide}
            onClick={(e) => (open?.key === x.key ? setOpen(null) : show(x, e.currentTarget))}>
            <Icon name={x.icon} />
            {x.items.some((it) => it.badge > 0) && <i className="dot" aria-hidden="true" />}
          </button>
        ))}
      </div>
      {g && (
        <div className="fly nav at" role="menu" aria-label={g.name} style={{ "--ft": open.top + "px", "--fl": open.left + "px" }}
          onMouseEnter={() => clearTimeout(timer.current)} onMouseLeave={hide}>
          <div className="cap nav-group">{g.name}</div>
          {g.items.map((it) => <Item key={it.label} it={it} all={g.items} />)}
        </div>
      )}
    </>
  );
}

export default function Sidebar() {
  const { user } = useAuth();
  const { pathname } = useLocation();
  const pathCode = projectCode(pathname);
  useEffect(() => { keepActing(pathname); }, [pathname]);   // issue 1794：离开代理卡所在项目即清代理标记
  // 六期 A157（CS10）：项目取不到（404：不存在或不是成员）时左栏回全局导航，不展示该代号的项目栏
  const [goneCode, setGoneCode] = useState(null);
  useEffect(() => {
    const f = (e) => setGoneCode(e.detail);
    window.addEventListener(PROJECT_GONE, f);
    return () => window.removeEventListener(PROJECT_GONE, f);
  }, []);
  useEffect(() => { if (goneCode && pathCode !== goneCode) setGoneCode(null); }, [pathCode, goneCode]);
  const code = pathCode && pathCode === goneCode ? null : pathCode;
  const [health, setHealth] = useState(null);
  const [sysOpen, setSysOpen] = useState(false);
  const business = hasBusinessRole(user);
  const sa = isSysAdmin(user);
  const [todo, setTodo] = useState(null);
  const [tick, setTick] = useState(0);
  useEffect(() => {      // 驾驶舱里办完事后重新取数
    const f = () => setTick((t) => t + 1);
    window.addEventListener(TODOS_EVENT, f);
    const off = onChange([TASKS, "quality_incidents"], f);   // 六期 A198：待办表重算、质量事件有变化时由推送通道通知，不轮询
    return () => { window.removeEventListener(TODOS_EVENT, f); off(); };
  }, []);
  useEffect(() => {      // 我的任务角标：本人能处理的待办数（与“我的任务”同一口径），换页时刷新
    if (!business && !sa) return;
    // 六期 C3：角标只算推送给本人的卡（默认今天必须与超时），其余进每日汇总
    api.myTasks({ brief: true }).then((d) => setTodo(notifySplit(d.tasks, user?.prefs))).catch(() => setTodo(null));
  }, [business, sa, pathname, tick, user?.prefs]);
  // #1198：质量事件未关闭数角标（总成 v2），业务负责人才取，换页时刷新
  const lead = canSee(user, "quality");
  const [qOpen, setQOpen] = useState(0);
  useEffect(() => {
    if (!lead) return;
    api.qualityIncidents("open", "").then((d) => setQOpen((d?.items || []).length)).catch(() => setQOpen(0));
  }, [lead, pathname, tick]);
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

  // issue 1406（57-v3）：左栏可收起，只留图形块与图标；记在本机浏览器
  const [mini, setMini] = useState(() => globalThis.localStorage?.getItem(FOLD_KEY) === "1");
  const fold = () => setMini((v) => { globalThis.localStorage?.setItem(FOLD_KEY, v ? "0" : "1"); return !v; });
  const groups = navGroups(user, todo, qOpen);
  const allItems = groups.flatMap((g) => g.items);
  const ok = health?.status === "ok";
  let n = 0;

  return (
    <aside ref={aside} className={`pnl side${mini ? " mini" : ""}`} aria-label="导航">
      <i ref={ind} className="nav-ind" aria-hidden="true" />
      <Link className="logo" to="/" aria-label="回到首页" title="回到首页">
        <LogoTile />
        <div className="logo-t logo-name"><Wordmark /></div>
      </Link>
      <button type="button" className="side-fold" onClick={fold} aria-pressed={mini}
        aria-label={mini ? "展开左栏" : "收起左栏"} title={mini ? "展开左栏" : "收起左栏"}>{mini ? "»" : "«"}</button>

      {code && business ? (
        <div className="side-proj" key={`p:${code}`}>
          <Strip groups={groups} />
          <ProjectRail code={code} />
        </div>
      ) : (
        <nav className="nav" aria-label="交付导航" key="g">
          {groups.map((g) => [
            g.cap && <div key={`c:${g.key}`} className="cap nav-group" style={{ "--i": n++ }}>{g.name}</div>,
            ...g.items.map((it) => <Item key={it.label} it={it} i={n++} all={allItems} />),
          ])}
        </nav>
      )}

      <section className="sys" aria-label="系统状态">
        <button type="button" className="sys-hd" aria-expanded={sysOpen} onClick={() => setSysOpen((v) => !v)}>
          <span className={`live ${health ? (ok ? "ok" : "bad") : ""}`} aria-hidden="true" />
          <span>{health ? (ok ? "系统正常" : "系统异常") : "检查中"}</span>
          <span className="sub ml-a">{sysOpen ? "收起" : "明细"}</span>
        </button>
        {sysOpen && health && Object.entries(health.checks || {}).map(([k, v]) => (
          <div key={k} className="sb sub">
            <span>{CHECKS[k] || k}</span>
            <span className={statusCls(v)} title={/^(down|warn)/.test(String(v)) ? String(v).replace(/^(down|warn):\s*/, "") : undefined}>{statusText(v)}</span>
          </div>
        ))}
      </section>

      <AccountMenu />
    </aside>
  );
}
