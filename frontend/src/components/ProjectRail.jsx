// 项目左栏（六期 A127，示意 47 v1.2“导航三层”第 2 层）：项目卡、新建项目、项目主页、按会议节点的工序树
// （n0 立项 … n5 结项，点节点展开收拢，子项 ≤4 字，彩灯带形状 = 状态）、“项目管理”组（跨节点汇总）、灯例。
// 取代四期 A37 / 五期 A51 的“输入 → 需求 → 分析 → 输出”交付链与 D1～D8 列表（交付件进“项目管理 › 交付件”）。
// 顾问对话只在每页右侧一个入口（五期 A63）。灯由 navTree.stepLights 用已有数据算；驾驶舱里办完待办后重新取数。
import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { TIER } from "../api.js";
import { progress } from "../cockpit/view.js";
import { LIGHTS, locate, MANAGE, nodesOf, stepLights, worst } from "../cockpit/navTree.js";
import { useCockpit } from "../cockpit/useCockpit.js";
import Icon from "./Icon.jsx";

const cls = ({ isActive }) => (isActive ? "on" : undefined);
const LNAME = Object.fromEntries(LIGHTS);
const Lamp = ({ l }) => <i className={`l l-${l}`} role="img" aria-label={LNAME[l]} />;

export default function ProjectRail({ code }) {
  const { pathname } = useLocation();
  const { p, pano, items } = useCockpit(code, pathname);   // 换页或办完待办时刷新灯与待办数（五期 A75 与各页同源）
  const depth = p?.depth;
  const here = locate(pathname, depth);
  const [open, setOpen] = useState(() => new Set(here.node ? [here.node] : []));
  useEffect(() => { if (here.node) setOpen((s) => (s.has(here.node) ? s : new Set(s).add(here.node))); }, [here.node]);
  const toggle = (id) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  const base = `/project/${encodeURIComponent(code)}`;
  const ring = progress(p);
  const tier = TIER[p?.tier] || TIER.standard;
  const lights = stepLights(p, pano, items, depth);
  const todo = items.length;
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
        <Icon name="dash" /><span className="lbl">项目主页</span>{todo > 0 && <span key={todo} className="n pop">{todo}</span>}
      </NavLink>
      <div className="cap nav-group" style={{ "--i": i++ }}>工序</div>
      <div className="tree" aria-label="工序">
        {nodesOf(depth).map(([id, name, kids]) => {
          const on = open.has(id);
          return (
            <div key={id} className="tnode" data-node={id}>
              <button type="button" className={`nd${on ? " open" : ""}`} aria-expanded={on} onClick={() => toggle(id)} style={{ "--i": i++ }}>
                <span className="car" aria-hidden="true">▸</span><Lamp l={worst(kids.map(([s]) => lights[s]))} /><span className="lbl">{name}</span>
              </button>
              <div className="kids" hidden={!on}>
                {kids.map(([seg, label]) => (
                  <NavLink key={seg} to={`${base}/${seg}`} className={() => (here.seg === seg ? "on" : undefined)} data-light={lights[seg]}>
                    <Lamp l={lights[seg]} /><span className="lbl">{label}</span>
                  </NavLink>
                ))}
              </div>
            </div>
          );
        })}
      </div>
      <div className="cap nav-group" style={{ "--i": i++ }}>项目管理</div>
      <div aria-label="项目管理" className="manage">
        {MANAGE.map(([seg, label]) => (
          <NavLink key={seg} to={`${base}/${seg}`} className={() => (here.seg === seg ? "on" : undefined)} style={{ "--i": i++ }}>
            <span className="lbl">{label}</span>
          </NavLink>
        ))}
      </div>
      <div className="rlegend" aria-label="灯例">{LIGHTS.map(([l, t]) => <span key={l}><Lamp l={l} /> {t}</span>)}</div>
    </nav>
  );
}
