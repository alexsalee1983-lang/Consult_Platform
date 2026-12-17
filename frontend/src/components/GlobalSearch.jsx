// 全局搜索（六期 A127 补 X15，示意 54 v4 顶栏“全局搜索：项目、交付件、知识”）：放在顶部一行右侧，左栏与面包屑由 A139 负责。
// 项目与页面在前端匹配（GET /api/projects、nav.js modulePages）；#1432（A190 N-04）交付件、证据、知识条目经
// GET /api/search 查（后端只给本人是成员的项目，红线 6）。最后一项把问题文字带进顾问对话抽屉。
// #1432 命令面板：Ctrl K（⌘K）聚焦后不输入即列常用动作与页面，↑↓ 选、Enter 去、Esc 收起。
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api } from "../api.js";
import { hasBusinessRole, useAuth } from "../auth.jsx";
import { modulePages } from "../nav.js";
import { delivTo } from "../cockpit/navTree.js";

const EV_TAB = { document: "docs", interview: "obs", observation: "obs" };
const pj = (code) => `/project/${encodeURIComponent(code)}`;

// 后端结果 → 列表项（交付件进交付件页，证据进回收页对应页签，条目进知识全景的条目详情）
export function remoteHits(r) {
  if (!r) return [];
  return [
    ...r.deliverables.map((d) => ({ to: delivTo(d.project, d.code), label: `${d.project} · ${d.title}`, kind: "交付件" })),
    ...r.evidences.map((e) => ({ to: `${pj(e.project)}/n2-run?tab=collect&sub=${EV_TAB[e.kind] || "docs"}`, label: `${e.project} · ${e.code} ${e.title}`, kind: "证据" })),
    ...r.kb_items.map((k) => ({ to: `/kb/panorama?item=${encodeURIComponent(k.doc_id)}`, label: `${k.doc_id} ${k.title}`, kind: "条目" })),
  ];
}

export default function GlobalSearch() {
  const { user } = useAuth();
  const nav = useNavigate();
  const { pathname, search } = useLocation();
  // 顾问对话只有右侧抽屉（#1236）：项目里就地打开，其余到“我的任务”打开公司知识问答
  const here = pathname.startsWith("/project/") ? pathname + search : "/my-tasks";
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const [projects, setProjects] = useState(null);
  const [remote, setRemote] = useState(null);
  const box = useRef(null);
  const wrap = useRef(null);
  useEffect(() => { setQ(""); setOpen(false); }, [pathname]);
  // issue 1406（57-v3）：Ctrl K（苹果机 ⌘K）任何页面直接聚焦搜索框；#1432 同时打开命令面板
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); box.current?.focus(); setOpen(true); }
    };
    const onDown = (e) => { if (!wrap.current?.contains(e.target)) setOpen(false); };
    window.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onDown);
    return () => { window.removeEventListener("keydown", onKey); document.removeEventListener("mousedown", onDown); };
  }, []);
  const business = hasBusinessRole(user);
  const t = q.trim().toLowerCase();
  useEffect(() => {      // #1432：交付件、证据、知识条目走后端，停手 250ms 再查，过期的结果丢掉
    setRemote(null);
    if (!t || !business) return undefined;
    let alive = true;
    const h = setTimeout(() => api.globalSearch(t).then((r) => alive && setRemote(r)).catch(() => {}), 250);   // 可忽略：后端搜索只是补充，失败时仍显示本地命中
    return () => { alive = false; clearTimeout(h); };
  }, [t, business]);
  useEffect(() => setActive(0), [t]);
  const load = () => {
    setOpen(true);
    if (projects === null && business) api.projects().then(setProjects).catch(() => setProjects([]));
  };
  const hit = (...s) => s.some((x) => String(x || "").toLowerCase().includes(t));
  const ask = (text) => ({ to: here, state: { openAdvisor: true, ask: text }, label: text ? `在顾问对话里问“${text}”` : "打开顾问对话", kind: text ? "知识" : "动作" });
  // 命令面板：常用动作 + 本人可进的页面（不输入时列出，输入后按字过滤）
  const actions = [
    ...(business ? [ask(""), { to: "/kb/intake", label: "投料：交一份知识材料", kind: "动作" }] : []),
    ...modulePages(user).map((m) => ({ to: m.to, label: m.label, kind: "页面" })),
  ];
  const results = !t ? (open ? actions : []) : [
    ...(projects || []).filter((p) => hit(p.code, p.service, p.industry)).slice(0, 5)
      .map((p) => ({ to: pj(p.code), label: `${p.code} · ${p.service || ""}`, kind: "项目" })),
    ...remoteHits(remote),
    ...actions.filter((a) => a.kind === "页面" && hit(a.label)),
    ...(business ? [ask(q.trim())] : []),   // #1236：打开本页右侧抽屉；#1432 问题文字带进输入框
  ];
  const close = () => { setQ(""); setOpen(false); box.current?.blur(); };
  const go = (r) => { close(); nav(r.to, r.state ? { state: r.state } : undefined); };
  const onKeyDown = (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (results.length) setActive((i) => (i + (e.key === "ArrowDown" ? 1 : results.length - 1)) % results.length);
    }
    if (e.key === "Enter" && results[active]) { e.preventDefault(); go(results[active]); }
    if (e.key === "Escape") { if (q) setQ(""); else close(); }
  };
  return (
    <div className="gsrch-w" ref={wrap}>
      <input ref={box} className="gsrch" type="search" aria-label="全局搜索" placeholder="搜索项目、交付件、知识条目"
        value={q} onFocus={load} onChange={(e) => { setQ(e.target.value); setOpen(true); }}
        aria-keyshortcuts="Control+K" role="combobox" aria-expanded={results.length > 0} aria-controls="gsrch-list"
        onKeyDown={onKeyDown} />
      {!q && <span className="kbd gsrch-k" aria-hidden="true">Ctrl K</span>}
      {results.length > 0 && (
        <ul id="gsrch-list" className="fly gsrch-r" role="listbox" aria-label={t ? "搜索结果" : "命令面板"}>
          {results.map((r, i) => (
            <li key={`${r.kind}:${r.to}:${r.label}`} role="option" aria-selected={i === active} className={i === active ? "on" : undefined}>
              <Link to={r.to} state={r.state} onClick={close}><span className="sub">{r.kind}</span>{r.label}</Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
