// 项目栏（四期 A37，docs/交付链输入输出方案.md 8.1；五期 A51 并进左栏，示意 13）：项目卡（名称、档位、进度环）、新建项目、
// 全景、顾问对话、“输入 → 需求 → 分析 → 输出”竖向交付链（已过绿点、当前琥珀点、进度填充、待办数），D1～D8 挂在“输出”下带状态点，
// 调研助手、设置。驾驶舱悬停关口时高亮该关口的交付件；驾驶舱里办完待办后重新取数。
import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { api, TIER } from "../api.js";
import { chainSteps, delivDot, HL_EVENT, progress, TODOS_EVENT, todos } from "../cockpit/view.js";
import Icon from "./Icon.jsx";

const cls = ({ isActive }) => (isActive ? "on" : undefined);

export default function ProjectRail({ code }) {
  const { pathname } = useLocation();
  const [p, setP] = useState(null);
  const [pano, setPano] = useState(null);
  const [cust, setCust] = useState(null);
  const [hl, setHl] = useState([]);
  const [tick, setTick] = useState(0);
  useEffect(() => {
    const onHl = (e) => setHl(Array.isArray(e.detail) ? e.detail : []);
    const onTodo = () => setTick((t) => t + 1);
    window.addEventListener(HL_EVENT, onHl);
    window.addEventListener(TODOS_EVENT, onTodo);
    return () => { window.removeEventListener(HL_EVENT, onHl); window.removeEventListener(TODOS_EVENT, onTodo); };
  }, []);
  useEffect(() => {      // 换页或办完待办时刷新待办数与状态点
    let live = true;
    api.project(code).then((d) => live && setP(d)).catch(() => {});
    api.panorama(code).then((d) => live && setPano(d)).catch(() => {});
    api.customizations(code).then((d) => live && setCust(d.items)).catch(() => {});
    return () => { live = false; };
  }, [code, pathname, tick]);

  const base = `/project/${encodeURIComponent(code)}`;
  const ring = progress(p);
  const tier = TIER[p?.tier] || TIER.standard;
  const steps = chainSteps(p, pano, cust);
  const at = Math.max(0, steps.findLastIndex((s) => s.state));   // 进度填充到当前一站
  const todo = pano ? todos(pano).length : 0;
  const inDeliv = pathname.includes("/deliverables");
  let i = 0;
  return (
    <nav className="rail" aria-label="项目导航">
      <div className="pcard" style={{ "--i": i++ }}>
        <span className="ring" style={{ "--v": ring.pct }} role="img" aria-label={`已签署 ${ring.signed} / ${ring.all}`}>
          <i>{ring.signed}/{ring.all}</i>
        </span>
        <div style={{ minWidth: 0 }}>
          <div className="mono" style={{ fontWeight: 700, color: "var(--tx)" }}>{code}</div>
          <div className="sub" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{p?.service || ""}</div>
          {p && <span className={`chip ${p.tier === "strict" ? "c-r" : "c-c"}`}>{tier.label}</span>}
        </div>
      </div>
      <Link className="it" to="/projects?new=1" style={{ "--i": i++ }}><Icon name="proj" /><span className="lbl">＋ 新建项目</span></Link>
      <NavLink className={cls} to={base} end style={{ "--i": i++ }}>
        <Icon name="dash" /><span className="lbl">全景</span>{todo > 0 && <span key={todo} className="n pop">{todo}</span>}
      </NavLink>
      <NavLink className={cls} to={`/chat/${encodeURIComponent(code)}`} style={{ "--i": i++ }}>
        <Icon name="chat" /><span className="lbl">顾问对话</span>
      </NavLink>
      <div className="cap nav-group" style={{ "--i": i++ }}>交付链</div>
      <div className="chain" aria-label="交付链" style={{ "--at": at }}>
        <i className="chain-fill" aria-hidden="true" />
        {steps.map((s) => (
          <NavLink key={s.seg} to={`${base}/${s.seg}`} data-state={s.state || "todo"} style={{ "--i": i++ }}
            className={({ isActive }) => [`s-${s.state || "todo"}`, isActive || (s.seg === "output" && inDeliv) ? "on" : ""].join(" ").trim()}>
            <span className="lbl">{s.label}</span>{s.n > 0 && <span key={s.n} className="n pop">{s.n}</span>}
          </NavLink>
        ))}
      </div>
      <div className="sub2" aria-label="交付件">
        {(p?.deliverables || []).map((d) => (
          <NavLink key={d.code} to={`${base}/deliverables/${d.code}`} title={d.dropped ? `${d.title}（已去掉）` : d.title}
            style={{ "--i": i++, ...(d.dropped ? { opacity: 0.45 } : {}) }}
            className={({ isActive }) => [isActive ? "on" : "", hl.includes(d.code) ? "hl" : ""].join(" ").trim() || undefined}>
            <i className={`sd sd-${delivDot(d.status) || "todo"}`} aria-hidden="true" /><span className="lbl"><span className="mono">{d.code}</span> {d.title}</span>
          </NavLink>
        ))}
      </div>
      <div className="cap nav-group" style={{ "--i": i++ }}>现场</div>
      <Link to={`${base}/survey`} title="现场用，全屏打开" style={{ "--i": i++ }}><Icon name="field" /><span className="lbl">调研助手 ⤢</span></Link>
      <NavLink className={cls} to={`${base}/settings`} style={{ "--i": i++ }}><Icon name="gear" /><span className="lbl">设置</span></NavLink>
    </nav>
  );
}
