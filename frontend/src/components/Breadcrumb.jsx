// 六期 A139 页头面包屑（总成 2.1 第 2 条，示意 52 ②）：“我的项目 / BANK-A / 当前页”每段可点，项目名旁 ⇅ 直接切换到另一个项目。
// 只在项目里显示；切换列表用“我的项目”同一接口（只列本人能进的项目，权限不变）。
import { useEffect, useRef, useState } from "react";
import { Link, useLocation } from "react-router";
import { api } from "../api.js";
import { crumbs } from "../nav.js";
import { Loading } from "./common.jsx";

function Switch({ code }) {
  const [list, setList] = useState(null);
  const [open, setOpen] = useState(false);
  const box = useRef(null);
  const { pathname } = useLocation();
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e) => { if (!box.current?.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, [open]);
  const toggle = () => {
    if (!open && list === null) api.projects().then(setList).catch(() => setList([]));
    setOpen((v) => !v);
  };
  const others = (list || []).filter((p) => p.code !== code);
  return (
    <span ref={box} className="crumb-sw" onKeyDown={(e) => e.key === "Escape" && setOpen(false)}>
      <button type="button" className="crumb-btn" aria-label="切换项目" title="切换项目" aria-haspopup="menu" aria-expanded={open} onClick={toggle}>⇅</button>
      {open && (
        <div className="crumb-menu" role="menu" aria-label="切换项目">
          {list === null && <Loading inline />}
          {list !== null && others.length === 0 && <span className="sub">没有其他项目</span>}
          {others.map((p) => (
            <Link key={p.code} role="menuitem" to={`/project/${encodeURIComponent(p.code)}`}>
              <span className="mono">{p.code}</span> <span className="sub">{p.service || ""}</span>
            </Link>
          ))}
        </div>
      )}
    </span>
  );
}

export default function Breadcrumb() {
  const { pathname } = useLocation();
  const cs = crumbs(pathname);
  // 交付件页由页内的交付件面包屑显示（带“我的任务 / 签署与确认”前缀，六期 #919），顶部一行不重复
  if (!cs.length || /\/deliverables\//.test(pathname)) return null;
  return (
    <nav className="crumbs" aria-label="面包屑">
      {cs.map((c, i) => {
        const last = i === cs.length - 1;
        return (
          <span key={`${i}:${c.label}`} className="crumb">
            {i > 0 && <span className="crumb-sep" aria-hidden="true">/</span>}
            {last ? <span aria-current="page">{c.label}</span> : <Link to={c.to} className={c.project ? "mono" : undefined}>{c.label}</Link>}
            {c.project && <Switch code={c.label} />}
          </span>
        );
      })}
    </nav>
  );
}
