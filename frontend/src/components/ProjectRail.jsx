// 项目左栏（六期 A127，示意 47 v1.2“导航三层”第 2 层；X15 修订按示意 49 减挤；负责人 12-08 按示意 54 v4 刷新）：档位一行、驾驶舱、
// 按会议节点的工序树（立项 … 结项，节点后带会议日期，只展开一个节点（issue 1223），彩灯带形状 = 状态，状态说明在悬停提示；不显示节点编号），
// “项目管理”两项：交付管理（交付件 / 计划 / 变更 / 异常处理四页签）、交付设置。
// 项目卡、灯例去掉；顶部固定“← 我的项目”，项目切换在页头面包屑 ⇅（六期 A139）。
// 取代四期 A37 / 五期 A51 的“输入 → 需求 → 分析 → 输出”交付链与 D1～D8 列表（交付件进“项目管理 › 交付件”）。
// 顾问对话只在每页右侧一个入口（五期 A63）。驾驶舱里办完待办后重新取数。
// issue 1498（工序 v2 4.2）：灯改 5 态（等前置 / Agent 起草中 / 待人处理 / 待客户 / 已定稿，node-states，与页头状态行同源）+ 需更新琥珀小点；
// 段名右侧是该段“待我处理”数（只取我的任务，A188 单一来源，同驾驶舱数字）；点段名只展开 / 收拢，不记忆。node-states 没取到时退回旧灯。
import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { api } from "../api.js";
import { LIGHTS, locate, MANAGE, manageOf, nodesOf, stepLights, worst } from "../cockpit/navTree.js";
import { useCockpit } from "../cockpit/useCockpit.js";
import { currentNode, mmdd, nodeDates, railTier } from "../cockpit/home.js";
import { projectTally } from "../tasks/view.js";
import { mineBySeg, nodeState } from "../cockpit/nodeState.js";
import { NodeLamp } from "./NodeHeader.jsx";
import { RAIL_ICONS } from "../nav.js";
import Icon from "./Icon.jsx";
import TimePoint from "./TimePoint.jsx";

const cls = ({ isActive }) => (isActive ? "on" : undefined);
const LNAME = Object.fromEntries(LIGHTS);
const Lamp = ({ l }) => <i className={`l l-${l}`} role="img" aria-label={LNAME[l]} title={LNAME[l]} />;

export default function ProjectRail({ code }) {
  const { pathname } = useLocation();
  // issue 1462：在驾驶舱首页时先发首屏聚合（排在下面各取数之前），项目、全景、主计划等随后的取数都共用它
  const atHome = pathname.replace(/\/$/, "") === `/project/${encodeURIComponent(code)}`;
  useEffect(() => { if (atHome) Promise.resolve(api.cockpit(code)).catch(() => {}); }, [code, atHome]);   // 可忽略：只预取，失败（含 404）由各取数自己处理，这里不留未处理拒绝（issue 1952）
  const { p, pano, items, tasks } = useCockpit(code, pathname);   // 取数失败时灯与计数只是不亮：具体的“没取到，重试”由各页卡片显示（六期 A157）； 换页或办完待办时刷新灯与待办数（五期 A75 与各页同源）
  const depth = p?.depth;
  const here = locate(pathname, depth);
  // issue 1223（54-v4 openNode）：工序树只展开一个节点——当前页所在节点，不在工序里时为项目当前节点；点别的节点换成它，再点收起
  const home = p ? currentNode(p, depth) : "";
  const [open, setOpen] = useState(here.node || null);
  useEffect(() => { if (here.node) setOpen(here.node); }, [here.node]);
  useEffect(() => { if (home) setOpen((o) => (o === null ? home : o)); }, [home]);
  const toggle = (id) => setOpen((o) => (o === id ? "" : id));
  // 节点后的会议日期从主计划来（不另维护）；取不到只是不显示日期
  const [plan, setPlan] = useState(null);
  useEffect(() => {
    let live = true;
    api.pm(code).then((d) => live && setPlan(d.plan)).catch(() => {});   // 可忽略：只是节点后的会议日期，取不到不显示日期，工序树和状态灯照常
    return () => { live = false; };
  }, [code]);
  const dates = nodeDates(plan, depth);
  const [ns, setNs] = useState(null);
  useEffect(() => {
    let live = true;
    api.nodeStates(code).then((d) => live && setNs(d)).catch(() => live && setNs(null));   // 可忽略：没取到时退回旧灯，各页页头另显示“没取到，重试”
    return () => { live = false; };
  }, [code, pathname, tasks]);
  const st = Object.fromEntries((ns?.nodes || []).flatMap((n) => n.steps.map((x) => [x.seg, x])));
  const mine = mineBySeg(tasks, code);

  const base = `/project/${encodeURIComponent(code)}`;
  const lights = stepLights(p, pano, items, depth);
  const todo = projectTally(tasks, code).n;   // A188：与驾驶舱“本项目待办 N”、我的任务?project= 同一口径（/api/my-tasks）
  const chg = items.filter((t) => t.type === "change" || t.type === "cust").length;   // 交付管理角标：变更待判定（定制项、变更单）
  let i = 0;
  return (
    <nav className="rail" aria-label="项目导航">
      {/* 六期 A139：项目栏顶部固定“← 我的项目”，一点回列表 */}
      <Link className="rail-back" to="/projects" style={{ "--i": i++ }}><span className="lbl">← 我的项目</span></Link>
      {p && <div className="pjt sub" style={{ "--i": i++ }} title={p.service || undefined}>{railTier(p)}</div>}{/* 咨询档 · 数据档（54-v4） */}
      <div className="pjt" style={{ "--i": i++ }}><TimePoint /></div>{/* issue 2311：全局时点（服务器北京时间） */}
      <NavLink className={cls} to={base} end style={{ "--i": i++ }}>
        <Icon name={RAIL_ICONS.cockpit} /><span className="lbl">驾驶舱</span>{todo > 0 && <span key={todo} className="n pop">{todo}</span>}
      </NavLink>
      <div className="cap nav-group" style={{ "--i": i++ }}>工序</div>
      <div className="tree" aria-label="工序">
        {nodesOf(depth).map(([id, name, kids]) => {
          const on = open === id;
          const nm = kids.reduce((a, [s]) => a + (mine[s] || 0), 0);   // 该段待我处理数
          return (
            <div key={id} className="tnode" data-node={id}>
              <button type="button" className={`nd${on ? " open" : ""}`} aria-expanded={on} onClick={() => toggle(id)} style={{ "--i": i++ }}>
                <span className="car" aria-hidden="true">▸</span>
                {ns ? <NodeLamp state={nodeState(kids.map(([s]) => st[s]).filter(Boolean))} stale={kids.some(([s]) => st[s]?.stale?.length)} /> : <Lamp l={worst(kids.map(([s]) => lights[s]))} />}
                <span className="lbl">{name}</span>
                {dates[id] && <span className="w mono">{mmdd(dates[id])}</span>}
                {nm > 0 && <span className="n" title={`待我处理 ${nm} 项`}>{nm}</span>}
              </button>
              <div className="kids" hidden={!on}>
                {kids.map(([seg, label]) => (
                  <NavLink key={seg} to={`${base}/${seg}`} className={() => (here.seg === seg ? "on" : undefined)} data-light={st[seg]?.state || lights[seg]}>
                    {st[seg] ? <NodeLamp state={st[seg].state} stale={st[seg].stale?.length > 0} /> : <Lamp l={lights[seg]} />}<span className="lbl">{label}</span>
                    {mine[seg] > 0 && <span className="n">{mine[seg]}</span>}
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
            {seg === "docs" && chg > 0 && <span className="n" title={`变更待判定 ${chg} 条`}>{chg}</span>}
          </NavLink>
        ))}
        {/* 六期 A220（issue 1516）：严格保护项目多一项“严格保护”，集中显示五步进度（总成 5.11） */}
        {p?.tier === "strict" && (
          <NavLink to={`${base}/strict`} className={() => (here.seg === "strict" ? "on" : undefined)} style={{ "--i": i++ }}>
            <Icon name={RAIL_ICONS.strict} /><span className="lbl">严格保护</span>
          </NavLink>
        )}
      </div>
    </nav>
  );
}
