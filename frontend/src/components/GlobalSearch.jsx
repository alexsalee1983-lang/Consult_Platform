// 全局搜索（六期 A127 补 X15，示意 54 v4 顶栏“全局搜索：项目、交付件、知识”）：放在顶部一行右侧，左栏与面包屑由 A139 负责。
// 不新增接口：在本人可见的项目（GET /api/projects）和本人可进的页面（nav.js modulePages）里按字匹配，最后一项打开顾问对话抽屉问知识。
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api } from "../api.js";
import { hasBusinessRole, useAuth } from "../auth.jsx";
import { modulePages } from "../nav.js";

export default function GlobalSearch() {
  const { user } = useAuth();
  const nav = useNavigate();
  const { pathname, search } = useLocation();
  // 顾问对话只有右侧抽屉（#1236）：项目里就地打开，其余到“我的任务”打开公司知识问答
  const here = pathname.startsWith("/project/") ? pathname + search : "/my-tasks";
  const [q, setQ] = useState("");
  const [projects, setProjects] = useState(null);
  const box = useRef(null);
  useEffect(() => setQ(""), [pathname]);
  // issue 1406（57-v3）：Ctrl K（苹果机 ⌘K）任何页面直接聚焦搜索框
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); box.current?.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const business = hasBusinessRole(user);
  const load = () => {
    if (projects === null && business) api.projects().then(setProjects).catch(() => setProjects([]));
  };
  const t = q.trim().toLowerCase();
  const hit = (...s) => s.some((x) => String(x || "").toLowerCase().includes(t));
  const results = !t ? [] : [
    ...(projects || []).filter((p) => hit(p.code, p.service, p.industry)).slice(0, 5)
      .map((p) => ({ to: `/project/${encodeURIComponent(p.code)}`, label: `${p.code} · ${p.service || ""}`, kind: "项目" })),
    ...modulePages(user).filter((m) => hit(m.label)).map((m) => ({ to: m.to, label: m.label, kind: "页面" })),
    ...(business ? [{ to: here, state: { openAdvisor: true }, label: `在顾问对话里问“${q.trim()}”`, kind: "知识" }] : []),   // #1236：打开本页右侧抽屉
  ];
  const go = (r) => { setQ(""); box.current?.blur(); nav(r.to, r.state ? { state: r.state } : undefined); };
  return (
    <div className="gsrch-w">
      <input ref={box} className="gsrch" type="search" aria-label="全局搜索" placeholder="搜索项目、交付件、知识条目"
        value={q} onFocus={load} onChange={(e) => setQ(e.target.value)}
        aria-keyshortcuts="Control+K"
        onKeyDown={(e) => { if (e.key === "Enter" && results[0]) go(results[0]); if (e.key === "Escape") setQ(""); }} />
      {!q && <span className="kbd gsrch-k" aria-hidden="true">Ctrl K</span>}
      {results.length > 0 && (
        <ul className="fly gsrch-r" role="listbox" aria-label="搜索结果">
          {results.map((r) => (
            <li key={`${r.kind}:${r.to}:${r.label}`} role="option" aria-selected="false">
              <Link to={r.to} state={r.state} onClick={() => setQ("")}><span className="sub">{r.kind}</span>{r.label}</Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
