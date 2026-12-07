// 项目栏（六期 A99，docs/项目交付整体框架.md 14.2，示意 39）：项目卡 + 新建项目 + 项目主页；
// 上半“客户会议”：立项 + 5 场会，只展开当前会，每场分会前 / 会上 / 会后，挂 21 节点（节点编号 + 中文名，状态点 + 文字，
// 会议节点紫色描边，上游改动标“需更新”）；下半“项目资料”：原输入 / 需求 / 分析 / 输出四页降到这里，只查不干活，待办数仍同源（五期 A75）；
// 再下是现场调研助手、计划与周报、设置。顾问对话只在每页右侧一个入口（五期 A63）。驾驶舱悬停时高亮节点仍走 HL_EVENT。
import { useEffect, useState } from "react";
import { Link, NavLink, useLocation } from "react-router";
import { TIER } from "../api.js";
import { CHAIN, HL_EVENT, progress, segTodos } from "../cockpit/view.js";
import { useCockpit } from "../cockpit/useCockpit.js";
import { currentMeeting, flowNodes, MEETINGS, nodeHref, PHASES, STATE } from "../delivery/flow.js";
import Icon from "./Icon.jsx";

const cls = ({ isActive }) => (isActive ? "on" : undefined);
// 项目资料里四页的新名字（第六节：合同要点卡、授权台账、客户文件、通讯录、定制项与决定）
const MAT = { input: "合同与客户资料", requirements: "定制项与决定", analysis: "判断台", output: "交付件" };

export default function ProjectRail({ code }) {
  const { pathname } = useLocation();
  const [hl, setHl] = useState([]);
  useEffect(() => {
    const onHl = (e) => setHl(Array.isArray(e.detail) ? e.detail : []);
    window.addEventListener(HL_EVENT, onHl);
    return () => window.removeEventListener(HL_EVENT, onHl);
  }, []);
  const { p, pano, items, needs } = useCockpit(code, pathname);   // 换页或办完待办时刷新待办数与状态点（五期 A75 与四页同源）

  const base = `/project/${encodeURIComponent(code)}`;
  const ring = progress(p);
  const tier = TIER[p?.tier] || TIER.standard;
  const nodes = flowNodes({ p, pano, needs });
  const cur = currentMeeting(nodes);
  const [open, setOpen] = useState({});
  const isOpen = (id) => open[id] ?? id === cur;
  // 当前页对应的节点：同一页挂多个节点时只亮第一个
  const here = nodes.find((n) => n.to && pathname === `${base}/${n.to.split("#")[0]}`)?.no;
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

      <div className="cap nav-group" style={{ "--i": i++ }}>客户会议</div>
      <div className="meets" aria-label="客户会议">
        {MEETINGS.map((m) => {
          const ns = nodes.filter((n) => n.meet === m.id);
          const done = ns.every((n) => ["ok", "skip"].includes(n.state));
          const warn = ns.filter((n) => n.state === "warn" || n.state === "blk").length;
          return (
            <details key={m.id} className="meet" data-cur={m.id === cur || undefined} open={isOpen(m.id)} style={{ "--i": i++ }}
              onToggle={(e) => { const v = e.currentTarget.open; if (v !== isOpen(m.id)) setOpen((o) => ({ ...o, [m.id]: v })); }}>
              <summary>
                <i className={`sd sd-${done ? "ok" : m.id === cur ? "cur" : "todo"}`} aria-hidden="true" />
                <span className="lbl">{m.name}</span>
                {done && <span className="sub">已完成</span>}
                {warn > 0 && <span className="n">{warn}</span>}
              </summary>
              {Object.entries(PHASES).map(([ph, phName]) => {
                const list = ns.filter((n) => n.phase === ph);
                if (!list.length) return null;
                return (
                  <div key={ph} className="sub2" aria-label={`${m.name} · ${phName}`}>
                    {m.id !== "m0" && <span className="ph cap">{phName}</span>}
                    {list.map((n) => (
                      <Link key={n.no} to={nodeHref(base, n)} data-st={n.state} data-meeting={n.meeting || undefined}
                        title={[n.label, STATE[n.state][0], n.stale].filter(Boolean).join(" · ")}
                        className={[here === n.no ? "on" : "", (n.d || []).some((c) => hl.includes(c)) ? "hl" : ""].join(" ").trim() || undefined}
                        style={n.state === "skip" ? { opacity: 0.45 } : undefined}>
                        <i className="sd" aria-hidden="true" /><span className="lbl">{n.label}</span>
                        {n.stale && <span className="chip c-a" title={n.stale}>需更新</span>}
                      </Link>
                    ))}
                  </div>
                );
              })}
            </details>
          );
        })}
      </div>

      <div className="cap nav-group" style={{ "--i": i++ }}>项目资料</div>
      <div aria-label="项目资料">
        {CHAIN.map(([seg]) => {
          const n = segTodos(items, seg).length;
          return (
            <NavLink key={seg} to={`${base}/${seg}`} style={{ "--i": i++ }}
              className={({ isActive }) => (isActive || (seg === "output" && pathname.includes("/deliverables")) ? "on" : undefined)}>
              <Icon name="doc" /><span className="lbl">{MAT[seg]}</span>{n > 0 && <span key={n} className="n pop">{n}</span>}
            </NavLink>
          );
        })}
      </div>
      <div className="cap nav-group" style={{ "--i": i++ }}>现场与管理</div>
      <Link to={`${base}/survey`} title="现场用，全屏打开" style={{ "--i": i++ }}><Icon name="field" /><span className="lbl">调研助手 ⤢</span></Link>
      <NavLink className={cls} to={`${base}/pm`} style={{ "--i": i++ }}><Icon name="dash" /><span className="lbl">计划与周报</span></NavLink>
      <NavLink className={cls} to={`${base}/settings`} style={{ "--i": i++ }}><Icon name="gear" /><span className="lbl">设置</span></NavLink>
    </nav>
  );
}
