// 项目左栏（六期 A127，示意 47 v1.2“导航三层”第 2 层；X15 修订按示意 49 减挤；负责人 12-08 按示意 54 v4 刷新）：档位一行、驾驶舱、
// 按会议节点的工序树（立项 … 结项，点节点展开收拢，彩灯带形状 = 状态，状态说明在悬停提示；不显示节点编号），
// “项目管理”两项：交付管理（交付件 / 计划与人日 / 变更 / 异常处理四页签）、交付设置。
// 项目卡、灯例去掉；顶部固定“← 我的项目”，项目切换在页头面包屑 ⇅（六期 A139）。
// 取代四期 A37 / 五期 A51 的“输入 → 需求 → 分析 → 输出”交付链与 D1～D8 列表（交付件进“项目管理 › 交付件”）。
// 顾问对话只在每页右侧一个入口（五期 A63）。灯由 navTree.stepLights 用已有数据算；驾驶舱里办完待办后重新取数。
import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { TIER } from "../api.js";
import { LIGHTS, locate, MANAGE, manageOf, nodesOf, stepLights, worst } from "../cockpit/navTree.js";
import { useCockpit } from "../cockpit/useCockpit.js";
import { RAIL_ICONS } from "../nav.js";
import Icon from "./Icon.jsx";

const cls = ({ isActive }) => (isActive ? "on" : undefined);
const LNAME = Object.fromEntries(LIGHTS);
const Lamp = ({ l }) => <i className={`l l-${l}`} role="img" aria-label={LNAME[l]} title={LNAME[l]} />;

export default function ProjectRail({ code }) {
  const { pathname } = useLocation();
  const { p, pano, items } = useCockpit(code, pathname);   // 取数失败时灯与计数只是不亮：具体的“没取到，重试”由各页卡片显示（六期 A157）； 换页或办完待办时刷新灯与待办数（五期 A75 与各页同源）
  const depth = p?.depth;
  const here = locate(pathname, depth);
  const [open, setOpen] = useState(() => new Set(here.node ? [here.node] : []));
  useEffect(() => { if (here.node) setOpen((s) => (s.has(here.node) ? s : new Set(s).add(here.node))); }, [here.node]);
  const toggle = (id) => setOpen((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n; });

  const base = `/project/${encodeURIComponent(code)}`;
  const tier = TIER[p?.tier] || TIER.standard;
  const lights = stepLights(p, pano, items, depth);
  const todo = items.length;
  let i = 0;
  return (
    <nav className="rail" aria-label="项目导航">
      {/* 六期 A139：项目栏顶部固定“← 我的项目”，一点回列表 */}
      <Link className="rail-back" to="/projects" style={{ "--i": i++ }}><span className="lbl">← 我的项目</span></Link>
      {p && <div className="pjt sub" style={{ "--i": i++ }}>{p.service ? `${p.service} · ` : ""}{tier.label}</div>}
      <NavLink className={cls} to={base} end style={{ "--i": i++ }}>
        <Icon name={RAIL_ICONS.cockpit} /><span className="lbl">驾驶舱</span>{todo > 0 && <span key={todo} className="n pop">{todo}</span>}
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
      <div className="rsep" aria-hidden="true" />
      <div className="cap nav-group" style={{ "--i": i++ }}>项目管理</div>
      <div aria-label="项目管理" className="pm2">
        {MANAGE.map(([seg, label]) => (
          <NavLink key={seg} to={`${base}/${seg}`} className={() => (manageOf(here.seg) === seg ? "on" : undefined)} style={{ "--i": i++ }}>
            <Icon name={seg === "settings" ? RAIL_ICONS.settings : RAIL_ICONS.manage} /><span className="lbl">{label}</span>
          </NavLink>
        ))}
      </div>
    </nav>
  );
}
