import { useEffect, useState } from "react";
import { Link, Navigate, useLocation, useSearchParams } from "react-router";
import { api, RETENTION, TIER } from "../api.js";
import { hasRole, useAuth } from "../auth.jsx";
import { Loading } from "../components/common.jsx";
import { DensityToggle, SavedViews } from "../components/ListTools.jsx";
import { CHART_H, LIGHT_NAME, Radar } from "../components/charts.jsx";
import { kbLineLink } from "../kbWritable.js";
import KbLine from "../components/KbLine.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import NewProject from "../components/NewProject.jsx";
import Deletions from "./Deletions.jsx";
import Portfolio from "./Portfolio.jsx";
import { weekday, weekMeetings } from "./portfolioView.js";
import TimePoint from "../components/TimePoint.jsx";
import { legacyProjectsTab } from "../onsiteLegacy.js";
import { track } from "../speed.js";

const LIGHT_CLS = { ok: "l-ok", y: "l-y", r: "l-r", g: "l-g" };
const md = (d) => (d ? d.slice(5) : "");
// 总成附录 C“我的项目 · 筛选写地址”：代号 / 名称、保护档、阶段三项筛选都在地址上，可存视图、可复制链接
const FILTER_KEYS = ["q", "tier", "phase"];
function pick(projects, params, phases) {
  const q = (params.get("q") || "").trim().toLowerCase();
  const tier = params.get("tier") || "";
  const ph = params.get("phase") || "";
  const phase = phases.includes(ph) ? ph : "";   // 地址里不在选项内的阶段值忽略（issue 1906）
  return projects.filter((p) => (!q || `${p.code} ${p.service || ""}`.toLowerCase().includes(q))
    && (!tier || p.tier === tier) && (!phase || p.phase_name === phase));
}

// 六期 #1149 D13（总成 v2 第五节、54-v4 PCARD）：一个项目一张卡——概况一行（总灯、当前阶段、下一场客户会）、
// 五灯小雷达、主要问题按“客户 / 我方 / 知识”分（每类最多两条、红在前，点一条直达处理页）、下一关口与知识一行。
// 数据取 GET /api/projects/health（#1422：整页一次取齐各卡，不再逐卡请求；五灯按已有数据现算，阈值待专家复核）；保留期到期提示仍在卡上。
function ProjectCard({ p, h }) {
  const tier = TIER[p.tier] || TIER.standard;
  const base = `/project/${encodeURIComponent(p.code)}`;
  const to = (link) => (link === "kb" ? kbLineLink(h.kb) : `${base}/${link}`);
  const meet = h?.next_meeting;
  return (
    <article className="pnl pjc" aria-label={`项目 ${p.code}`}>
      <div className="row wrap">
        {h && <span className={`l ${LIGHT_CLS[h.light] || "l-g"}`} title={`总灯：${LIGHT_NAME[h.light] || ""}`} />}
        <Link to={base} className="pjn"><b className="mono">{p.code}</b> <span className="fw-b">{p.service}</span></Link>
        <span className={`u-chip ${tier.cls}`}>{tier.label}</span>
        {p.expert_pending?.length > 0 && (
          <span className="u-chip c-c" title={`公开方法版，待专家复核：${p.expert_pending.join("、")}`}>待专家复核</span>
        )}
        <span className="f1" />
        <span className="sub">当前</span><span>{p.phase_name}阶段 · 第 {p.week} / {p.total_weeks} 周</span>
        <span className="sub ml-3">下一场客户会</span>
        {meet ? <Link to={`${base}/${meet.page}`} aria-label="下一场客户会">{md(meet.date)} {meet.name}</Link> : <span>—</span>}
        {["due_soon", "due"].includes(p.retention_state) && (
          <span className={`u-chip ${RETENTION[p.retention_state].cls}`} title={`到期日 ${p.deletion_due_on}`}>
            {p.retention_state === "due" ? "保留期已到期" : `${p.days_to_deletion} 天后到期`}
          </span>
        )}
      </div>
      <div className="pjb">
        <div>{h ? <Radar items={h.lights} size={CHART_H.card} label={`${p.code} 五灯：${h.lights.map((x) => `${x.axis}${LIGHT_NAME[x.light]}`).join("、")}`} />
          : <div className="sub">五灯计算中</div>}</div>
        <div className="mw0">
          <div className="sub mb-2" title="按客户侧、我方、知识分列，每类最多两条，红灯在前；点一条直达处理页面">主要问题</div>
          <div className="iss" aria-label="主要问题">
            {(h?.issues || []).map((g) => (
              <div key={g.group} aria-label={`问题 · ${g.group}`}>
                <div className="cap">{g.group}</div>
                {g.items.length
                  ? g.items.map((x, i) => (
                    <Link key={i} className="isl" to={to(x.link)}><span className={`l ${LIGHT_CLS[x.light]}`} /><span>{x.text}</span></Link>))
                  : <div className="sub">无</div>}
              </div>
            ))}
          </div>
        </div>
        <div className="pjr col g6">
          <div className="sub">下一关口</div>
          <div>{h?.next_gate ? `${h.next_gate.stage}${h.next_gate.predicted ? ` · 预计 ${md(h.next_gate.predicted)}` : ""}` : p.next_milestone || "—"}</div>
          {h?.kb && <div className="sub"><KbLine line={h.kb} /></div>}
        </div>
      </div>
    </article>
  );
}

// 六期 issue 2007（60-v10 projects）：本周客户会——只列你参加的项目（本页只有本人是成员的项目），每项目取下一场客户会
function WeekMeetings({ projects, health }) {
  const rows = weekMeetings(projects, health);
  return (
    <section className="pnl pad" aria-label="本周客户会">
      <div className="row wrap"><b>本周客户会</b><span className="f1" /><span className="sub">只列你参加的</span></div>
      {rows.length ? (
        <div className="row g12 wrap mt6">
          {rows.map(({ p, m }) => (
            <Link key={p.code} to={`/project/${encodeURIComponent(p.code)}/${m.page}`} className="col">
              <b>{md(m.date)} {weekday(m.date)}</b>
              <span>{p.code} · {m.name}{p.tier === "strict" && <span className={`u-chip ${TIER.strict.cls} ml6`}>{TIER.strict.label}</span>}</span>
            </Link>))}
        </div>
      ) : <div className="sub mt6">本周没有你参加的客户会。</div>}
    </section>
  );
}

function ProjectList({ tabs }) {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();   // 项目栏“＋ 新建项目”带 ?new=1 进来直接打开立项（A37）
  const [creating, setCreating] = useState(params.get("new") === "1" && hasRole(user, "project_lead"));
  const [projects, setProjects] = useState(null);
  const [health, setHealth] = useState({});
  const [error, setError] = useState(null);

  // 六期 #919（#910 A7）：人要做的事只在“我的任务”出现一次，这里不再列“待我确认”，也不显示 Agent 代号
  const load = () => {
    api.projects().then(setProjects).catch(setError);
    Promise.resolve().then(() => api.projectsHealth()).then((d) => setHealth(d || {})).catch(() => setHealth({}));   // 健康卡取不到只是不显示灯
  };
  useEffect(() => { load(); }, []);

  if (!projects) return <Loading error={error} />;
  const lead = hasRole(user, "project_lead");
  const phases = [...new Set(projects.map((p) => p.phase_name).filter(Boolean))];
  const shown = pick(projects, params, phases);
  const setF = (k, v) => {   // 筛选改地址用 replace，不堆历史（A187 约定）
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    setParams(next, { replace: true });
  };

  return (
    <>
      <PageHeader cap={`我的项目 · ${projects.length} 个项目`} title="项目列表" desc="只列你参与的项目；点进去落到驾驶舱（会议时间线）">
        <TimePoint />
        {projects.length > 0 && <SavedViews page="projects" keys={FILTER_KEYS} />}
        {lead
          ? <button className="u-btn pri" disabled={creating} onClick={() => setCreating(true)}>＋ 新建项目</button>
          : <button className="u-btn pri" disabled title="立项需要“业务负责人”角色">＋ 新建项目</button>}
      </PageHeader>
      {tabs}
      <div className="col g12 mw0">
        {projects.length > 0 && <WeekMeetings projects={projects} health={health} />}
        {creating && <NewProject onClose={() => { setCreating(false); load(); }} />}
        {(projects.length > 1 || FILTER_KEYS.some((k) => params.get(k))) && (
          <div className="row g10 wrap list-bar" aria-label="列表工具">
            <span className="f1" />
            <input className="inp sm" aria-label="按代号或名称筛" placeholder="代号或名称" value={params.get("q") || ""} onChange={(e) => setF("q", e.target.value)} />
            <select className="sm" aria-label="保护档" value={params.get("tier") || ""} onChange={(e) => setF("tier", e.target.value)}>
              <option value="">全部保护档</option>
              {Object.entries(TIER).map(([k, t]) => <option key={k} value={k}>{t.label}</option>)}
            </select>
            <select className="sm" aria-label="阶段" value={phases.includes(params.get("phase")) ? params.get("phase") : ""} onChange={(e) => setF("phase", e.target.value)}>
              <option value="">全部阶段</option>
              {phases.map((x) => <option key={x} value={x}>{x}</option>)}
            </select>
            <span className="sub">共 {projects.length} 个，筛出 {shown.length} 个</span>
            <DensityToggle />
          </div>
        )}
        {projects.length > 0
          ? <div className="sb sub px-1"><span>项目 · 五灯 · 主要问题（有红灯的排在前面）</span><span>点击进入项目驾驶舱</span></div>
          : lead
            ? <EmptyState title="还没有项目" action={!creating && <button className="u-btn" onClick={() => setCreating(true)}>＋ 新建项目</button>}>
                你是业务负责人，可以立项；立项后把项目经理和顾问加入项目。
              </EmptyState>
            : <EmptyState title="你还不是任何项目的成员，请项目经理把你加入">加入后项目会出现在这里，点进去就是项目驾驶舱。</EmptyState>}
        {projects.length > 0 && !shown.length && <div className="sub p-1">没有符合筛选的项目，清空筛选再看。</div>}
        {shown.map((p) => <ProjectCard key={p.code} p={p} h={health[p.code] || null} />)}
        <div className="sub p-1">严格保护项目的资料不出客户现场，平台只接收客户书面同意后的去标识摘要卡。</div>
      </div>
    </>
  );
}

// 六期 A140 → issue 2007 → issue 2071（负责人 12-23，60-v10 左栏三项入口）：项目列表 /projects、项目总览 /portfolio、资料删除 /deletions
// 各是一页（左栏各一项），页头下的三页签只是互相跳转的链接；项目总览、资料删除只给业务负责人（团队负载在项目总览里）。
// 旧书签 /projects?tab=overview|deletions 经 onsiteLegacy.js 跳到新页并记一次埋点。
const TABS = [["list", "/projects", "项目列表"], ["overview", "/portfolio", "项目总览"], ["deletions", "/deletions", "资料删除"]];
function ProjectTabs({ on }) {
  const { user } = useAuth();
  const lead = hasRole(user, "project_lead");
  return (
    <div className="u-tabs" role="tablist">
      {TABS.filter(([k]) => lead || k === "list").map(([k, to, v]) => (
        <Link key={k} to={to} role="tab" aria-selected={on === k} className={on === k ? "on" : ""}>{v}</Link>))}
    </div>
  );
}

export function PortfolioPage() {
  return <Portfolio tabs={<ProjectTabs on="overview" />} />;
}

export function DeletionsPage() {
  return <><PageHeader cap="我的项目 · 业务负责人" title="资料删除" /><ProjectTabs on="deletions" /><Deletions embedded /></>;
}

export default function Projects() {
  const { search } = useLocation();
  const old = legacyProjectsTab(search);
  useEffect(() => { if (old) track("/projects", old.action, 0); }, [old?.action]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (old) return <Navigate to={old.to} replace />;
  return <ProjectList tabs={<ProjectTabs on="list" />} />;
}
