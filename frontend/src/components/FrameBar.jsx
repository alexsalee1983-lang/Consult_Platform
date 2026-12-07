// 统一外框顶栏（六期 A127 补 X15，对齐基线 v1.0 X15/X16，示意 48、49）：只放品牌、面包屑、全局搜索、头像。
// 模块入口全部在左栏；头像下拉放个人设置、平台设置、退出（左栏不再有“设置”组和用户块）。
// 全局搜索不新增接口：在本人可见的项目（GET /api/projects）和本人可进的模块页里按字匹配，最后一项转顾问对话问知识。
import { useEffect, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api } from "../api.js";
import { hasBusinessRole, PASSWORD_PATH, ROLE_NAMES, useAuth } from "../auth.jsx";
import { stepName } from "../cockpit/navTree.js";
import { modulePages } from "./Sidebar.jsx";

const KB_NAMES = { health: "健康总览", intake: "投料箱", review: "知识审批", bench: "专家工作台", batches: "入库批次", sources: "来源与采集",
  poison: "投毒处置", signoff: "专家认可", extraction: "经验萃取", rules: "规则与阈值" };
const ADMIN_NAMES = { users: "用户与角色", models: "模型配置", "runtime-config": "运行层门槛与开关" };

// 面包屑：[[名称, 链接或空]]；最后一项是当前页，不带链接
export function crumbOf(pathname) {
  const [, a = "", b = "", c = ""] = pathname.split("/").map((s) => decodeURIComponent(s));
  const proj = ["我的项目", "/projects"];
  if (a === "my-tasks") return [["我的任务", ""]];
  if (a === "advisor") return [["顾问对话", ""]];
  if (a === "projects") return [["我的项目", ""]];
  if (a === "portfolio") return [proj, ["项目总览", ""]];
  if (a === "deletions") return [proj, ["资料删除", ""]];
  if (a === "chat" && b) return [proj, [b, `/project/${encodeURIComponent(b)}`], ["顾问对话", ""]];
  if (a === "project" && b) {
    const seg = c === "deliverables" ? "docs" : c;
    return [proj, [b, seg ? `/project/${encodeURIComponent(b)}` : ""], ...(seg ? [[stepName(seg) || seg, ""]] : [])];
  }
  if (a === "kb") return [["知识中心", "/kb/intake"], [KB_NAMES[b] || "下钻", ""]];
  if (a === "system") return [["系统", ""]];   // 示意 54 v4：旧名已取消，统一叫“系统”
  if (a === "audit") return [["系统", "/system"], ["审计日志", ""]];
  if (a === "settings") return [["平台设置", ""]];
  if (a === "admin") return [["平台设置", "/settings"], [ADMIN_NAMES[b] || b, ""]];
  if (a === "account") return [["个人设置", "/settings"], ["修改口令", ""]];
  return [];
}

function Search() {
  const { user } = useAuth();
  const nav = useNavigate();
  const { pathname } = useLocation();
  const [q, setQ] = useState("");
  const [projects, setProjects] = useState(null);
  const box = useRef(null);
  useEffect(() => setQ(""), [pathname]);
  const load = () => {
    if (projects === null && hasBusinessRole(user)) api.projects().then(setProjects).catch(() => setProjects([]));
  };
  const t = q.trim().toLowerCase();
  const hit = (...s) => s.some((x) => String(x || "").toLowerCase().includes(t));
  const results = !t ? [] : [
    ...(projects || []).filter((p) => hit(p.code, p.service, p.industry)).slice(0, 5)
      .map((p) => ({ to: `/project/${encodeURIComponent(p.code)}`, label: `${p.code} · ${p.service || ""}`, kind: "项目" })),
    ...modulePages(user).filter((m) => hit(m.label)).map((m) => ({ to: m.to, label: m.label, kind: "页面" })),
    ...(hasBusinessRole(user) ? [{ to: "/advisor", label: `在顾问对话里问“${q.trim()}”`, kind: "知识" }] : []),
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

function Avatar() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const { pathname } = useLocation();
  const w = useRef(null);
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return undefined;
    const f = (e) => { if (!w.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", f);
    return () => document.removeEventListener("mousedown", f);
  }, [open]);
  const name = user?.displayName || user?.username || "";
  return (
    <div className="avw" ref={w} onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
      <button type="button" className="avatar" aria-label="个人菜单" aria-haspopup="menu" aria-expanded={open} title={name}
        onClick={() => setOpen((v) => !v)}>{name.slice(0, 1)}</button>
      {open && (
        <div className="fly av-menu" role="menu" aria-label="个人菜单">
          <div className="av-who">
            <div>{name}</div>
            <div className="sub">{(user?.roles || []).map((r) => ROLE_NAMES[r] || r).join("、") || user?.username}</div>
          </div>
          <Link role="menuitem" to={PASSWORD_PATH}>个人设置</Link>
          <Link role="menuitem" to="/settings">平台设置</Link>
          <button type="button" role="menuitem" onClick={logout}>退出</button>
        </div>
      )}
    </div>
  );
}

export default function FrameBar() {
  const { pathname } = useLocation();
  const crumb = crumbOf(pathname);
  return (
    <header className="framebar">
      <Link className="logo" to="/" aria-label="回到首页" title="回到首页">
        <div className="logo-mark">
          <svg aria-hidden="true" width="17" height="17" viewBox="0 0 24 24" fill="none" style={{ stroke: "var(--obs)" }} strokeWidth="2.4" strokeLinejoin="round">
            <path d="M12 2l8 3v6c0 5-3.4 9.3-8 11-4.6-1.7-8-6-8-11V5z" />
            <path d="M8.5 12l2.5 2.5 4.5-5" strokeLinecap="round" />
          </svg>
        </div>
        <span className="logo-t">安全咨询专家平台</span>
      </Link>
      <nav className="fcrumb" aria-label="面包屑">
        {crumb.map(([label, to], i) => (
          <span key={`${i}:${label}`}>{i > 0 && <span className="sep" aria-hidden="true">›</span>}
            {to ? <Link to={to}>{label}</Link> : <b aria-current={i === crumb.length - 1 ? "page" : undefined}>{label}</b>}
          </span>
        ))}
      </nav>
      <Search />
      <Avatar />
    </header>
  );
}
