// 全局搜索（六期 A127 补 X15，示意 54 v4 顶栏“全局搜索：项目、交付件、知识”）：放在顶部一行右侧，左栏与面包屑由 A139 负责。
// 不新增接口：在本人可见的项目（GET /api/projects）和本人可进的页面（nav.js modulePages）里按字匹配，最后一项转顾问对话问知识。
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api } from "../api.js";
import { hasBusinessRole, useAuth } from "../auth.jsx";
import { modulePages } from "../nav.js";

export default function GlobalSearch() {
  const { user } = useAuth();
  const nav = useNavigate();
  const { pathname } = useLocation();
  const [q, setQ] = useState("");
  const [projects, setProjects] = useState(null);
  const box = useRef(null);
  useEffect(() => setQ(""), [pathname]);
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
    ...(business ? [{ to: "/advisor", label: `在顾问对话里问“${q.trim()}”`, kind: "知识" }] : []),
  ];
  const go = (r) => { setQ(""); box.current?.blur(); nav(r.to); };
  return (
    <div className="gsrch-w">
      <input ref={box} className="gsrch" type="search" aria-label="全局搜索" placeholder="全局搜索：项目、页面、知识"
        value={q} onFocus={load} onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => { if (e.key === "Enter" && results[0]) go(results[0]); if (e.key === "Escape") setQ(""); }} />
      {results.length > 0 && (
        <ul className="fly gsrch-r" role="listbox" aria-label="搜索结果">
          {results.map((r) => (
            <li key={`${r.kind}:${r.to}:${r.label}`} role="option" aria-selected="false">
              <Link to={r.to} onClick={() => setQ("")}><span className="sub">{r.kind}</span>{r.label}</Link>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
