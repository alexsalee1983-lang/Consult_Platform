import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, RETENTION, TIER } from "../api.js";
import { hasRole, useAuth } from "../auth.jsx";
import { scoreTone } from "../colors.js";
import { Loading, PhaseBar, TopBar } from "../components/common.jsx";
import KbLine from "../components/KbLine.jsx";
import { EmptyState } from "../components/kit.jsx";
import NewProject from "../components/NewProject.jsx";
import Deletions from "./Deletions.jsx";
import Portfolio from "./Portfolio.jsx";

function ProjectCard({ p }) {
  const tier = TIER[p.tier] || TIER.standard;
  const [kbLine, setKbLine] = useState(null);   // 六期 A91：本项目一行，只取本项目
  useEffect(() => { api.kbLine(p.code).then(setKbLine).catch(() => setKbLine(null)); }, [p.code]);
  const scoreColor = scoreTone(p.posture_score);
  return (
    <Link to={`/project/${encodeURIComponent(p.code)}`} className="pnl" style={{ padding: "14px 16px", display: "grid", gridTemplateColumns: "minmax(0,1fr) 220px 120px", gap: 18, alignItems: "center", color: "inherit", textDecoration: "none" }}>
      <div style={{ display: "flex", flexDirection: "column", gap: 6, minWidth: 0 }}>
        <div className="row" style={{ flexWrap: "wrap" }}>
          <span className="mono" style={{ fontWeight: 700, color: "var(--tx)" }}>{p.code}</span>
          <span style={{ fontSize: 16, fontWeight: 700 }}>{p.service}</span>
          <span className={`chip ${tier.cls}`}>{tier.label}</span>
          {p.expert_pending?.length > 0 && (
            <span className="chip c-c" title={`公开方法版，待专家复核：${p.expert_pending.join("、")}`}>待专家复核</span>
          )}
        </div>
        <div className="row sub" style={{ flexWrap: "wrap" }}>
          <span>{p.industry}</span>·<span>第 {p.week} / {p.total_weeks} 周</span>·<span>下一步：{p.next_milestone}</span>
        </div>
        {kbLine && <div className="sub"><KbLine line={kbLine} inCard /></div>}
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
        <PhaseBar phase={p.phase} />
        <div className="sb sub"><span>{p.phase_name}阶段</span><span>验收</span></div>
      </div>
      <div style={{ display: "flex", flexDirection: "column", alignItems: "flex-end", gap: 4 }}>
        <span className="mono" style={{ fontSize: 22, fontWeight: 700, color: scoreColor }}>{p.posture_score ?? "—"}</span>
        {["due_soon", "due"].includes(p.retention_state) && (
          <span className={`chip ${RETENTION[p.retention_state].cls}`} title={`到期日 ${p.deletion_due_on}`}>
            {p.retention_state === "due" ? "保留期已到期" : `${p.days_to_deletion} 天后到期`}
          </span>
        )}
      </div>
    </Link>
  );
}

function ProjectList() {
  const { user } = useAuth();
  const [params] = useSearchParams();   // 项目栏“＋ 新建项目”带 ?new=1 进来直接打开立项（A37）
  const [creating, setCreating] = useState(params.get("new") === "1" && hasRole(user, "project_lead"));
  const [projects, setProjects] = useState(null);
  const [error, setError] = useState(null);

  // 六期 #919（#910 A7）：人要做的事只在“我的任务”出现一次，这里不再列“待我确认”，也不显示 Agent 代号
  const load = () => api.projects().then(setProjects).catch(setError);
  useEffect(() => { load(); }, []);

  if (!projects) return <Loading error={error} />;
  const lead = hasRole(user, "project_lead");

  return (
    <>
      <TopBar cap={`交付 · ${projects.length} 个进行中项目`} title="我的项目">
        {/* 六期 A139：左栏不再单列项目总览；A140 改成页内“项目列表 / 项目总览”页签前，负责人先从这里进 */}
        {lead && <Link className="btn" to="/portfolio">项目总览</Link>}
        {lead
          ? <button className="btnp" disabled={creating} onClick={() => setCreating(true)}>＋ 新建项目</button>
          : <button className="btnp" disabled title="立项需要“咨询业务负责人”角色">＋ 新建项目</button>}
      </TopBar>
      <div style={{ display: "flex", flexDirection: "column", gap: 12, minWidth: 0 }}>
        {creating && <NewProject onClose={() => { setCreating(false); load(); }} />}
        {projects.length > 0
          ? <div className="sb sub" style={{ padding: "0 4px" }}><span>项目 · 阶段 · 态势评分</span><span>点击进入项目驾驶舱</span></div>
          : lead
            ? <EmptyState title="还没有项目" action={!creating && <button className="btnp" onClick={() => setCreating(true)}>＋ 新建项目</button>}>
                你是咨询业务负责人，可以立项；立项后把项目经理和顾问加入项目。
              </EmptyState>
            : <EmptyState title="你还不是任何项目的成员，请项目经理把你加入">加入后项目会出现在这里，点进去就是项目驾驶舱。</EmptyState>}
        {projects.map((p) => <ProjectCard key={p.code} p={p} />)}
        <div className="sub" style={{ padding: "4px" }}>严格档项目的资料不出客户现场，平台只接收客户书面同意后的去标识摘要卡。</div>
      </div>
    </>
  );
}

// 六期 A140：我的项目两页签。项目总览只给咨询业务负责人，资料删除记录是项目总览里的子页签；
// 旧地址 /portfolio、/deletions 由 App.jsx 转到 ?tab=overview、?tab=deletions
export default function Projects() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const lead = hasRole(user, "project_lead");
  const q = params.get("tab");
  const tab = lead && (q === "overview" || q === "deletions") ? "overview" : "list";
  const sub = lead && q === "deletions" ? "deletions" : "overview";
  const go = (t) => setParams(t === "list" ? {} : { tab: t });
  return (
    <>
      <div className="tabs" role="tablist" style={{ marginBottom: 12 }}>
        {[["list", "项目列表"], lead && ["overview", "项目总览"]].filter(Boolean).map(([k, v]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => go(k)}>{v}</button>))}
      </div>
      {tab === "list" && <ProjectList />}
      {tab === "overview" && (
        <>
          <div className="tabs" role="tablist" aria-label="项目总览子页签" style={{ marginBottom: 12 }}>
            {[["overview", "项目总览"], ["deletions", "资料删除记录"]].map(([k, v]) => (
              <button key={k} type="button" role="tab" aria-selected={sub === k} className={sub === k ? "on" : ""} onClick={() => go(k)}>{v}</button>))}
          </div>
          {sub === "overview" ? <Portfolio embedded /> : <Deletions embedded />}
        </>
      )}
    </>
  );
}
