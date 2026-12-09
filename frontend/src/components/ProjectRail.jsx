// 项目栏（四期 A37，docs/交付链输入输出方案.md 8.1；五期 A51 并进左栏，示意 13）：项目卡（名称、档位、进度环）、新建项目、
// 全景、“输入 → 需求 → 分析 → 输出”竖向交付链（已过绿点、当前琥珀点、进度填充、待办数），D1～D8 挂在“输出”下带状态点，
// 调研助手；末尾“项目管理”组两项：交付管理（四页签）、交付设置（六期 A171，示意 54-v4）。顾问对话只在每页右侧一个入口（五期 A63），这里不再放。驾驶舱悬停关口时高亮该关口的交付件；驾驶舱里办完待办后重新取数。
import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { TIER } from "../api.js";
import { chainSteps, delivDot, HL_EVENT, progress } from "../cockpit/view.js";
import { useCockpit } from "../cockpit/useCockpit.js";
import { inManage } from "../delivery.js";
import { RAIL_ICONS } from "../nav.js";
import Icon from "./Icon.jsx";
import { delivName } from "../delivNames.js";   // 六期 #920：界面只写中文名

const cls = ({ isActive }) => (isActive ? "on" : undefined);

export default function ProjectRail({ code }) {
  const { pathname } = useLocation();
  const [hl, setHl] = useState([]);
  useEffect(() => {
    const onHl = (e) => setHl(Array.isArray(e.detail) ? e.detail : []);
    window.addEventListener(HL_EVENT, onHl);
    return () => window.removeEventListener(HL_EVENT, onHl);
  }, []);
  const { p, pano, items } = useCockpit(code, pathname);   // 换页或办完待办时刷新待办数与状态点（五期 A75 与四页同源）

  const base = `/project/${encodeURIComponent(code)}`;
  const ring = progress(p);
  const tier = TIER[p?.tier] || TIER.standard;
  const steps = chainSteps(p, pano, items);
  const at = Math.max(0, steps.findLastIndex((s) => s.state));   // 进度填充到当前一站
  const todo = items.length;
  const inDeliv = pathname.includes("/deliverables");
  let i = 0;
  return (
    <nav className="rail" aria-label="项目导航">
      {/* 六期 A139：项目栏顶部固定“← 我的项目”，一点回列表 */}
      <Link className="rail-back" to="/projects" style={{ "--i": i++ }}><span className="lbl">← 我的项目</span></Link>
      <div className="pcard" style={{ "--i": i++ }}>
        <span className="ring" style={{ "--v": ring.pct }} role="img" aria-label={`已签署 ${ring.signed} / ${ring.all}`}>
          <i>{ring.signed}/{ring.all}</i>
        </span>
        <div className="mw0">
          <div className="mono" style={{ fontWeight: 700, color: "var(--tx)" }}>{code}</div>
          <div className="sub" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{p?.service || ""}</div>
          {p && <span className={`chip ${p.tier === "strict" ? "c-v" : "c-c"}`}>{tier.label}</span>}
        </div>
      </div>
      <Link className="it" to="/projects?new=1" style={{ "--i": i++ }}><Icon name={RAIL_ICONS.newProject} /><span className="lbl">新建项目</span></Link>
      <NavLink className={cls} to={base} end style={{ "--i": i++ }}>
        <Icon name={RAIL_ICONS.cockpit} /><span className="lbl">驾驶舱</span>{todo > 0 && <span key={todo} className="n pop">{todo}</span>}
      </NavLink>
      <NavLink className={cls} to={`${base}/kickoff`} style={{ "--i": i++ }} title="启动会前的四件材料与“请您确认”清单">
        <Icon name={RAIL_ICONS.kickoff} /><span className="lbl">启动包（会前）</span>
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
            <i className={`sd sd-${delivDot(d.status) || "todo"}`} aria-hidden="true" /><span className="lbl">{delivName(d.code, d.title)}</span>
          </NavLink>
        ))}
      </div>
      <div className="cap nav-group" style={{ "--i": i++ }}>现场</div>
      <Link to={`${base}/survey`} title="现场用，全屏打开" style={{ "--i": i++ }}><Icon name={RAIL_ICONS.survey} /><span className="lbl">调研助手 ⤢</span></Link>
      <div role="group" aria-label="项目管理" style={{ "--i": i++ }}>
        <div className="cap nav-group">项目管理</div>
        <NavLink to={`${base}/docs`} className={() => (inManage(pathname) ? "on" : undefined)}
          title="交付件 · 计划与人日 · 变更 · 异常处理"><Icon name={RAIL_ICONS.manage} /><span className="lbl">交付管理</span></NavLink>
        <NavLink className={cls} to={`${base}/settings`} title="团队与转交 · 定制 · 对外格式"><Icon name={RAIL_ICONS.settings} /><span className="lbl">交付设置</span></NavLink>
      </div>
    </nav>
  );
}
