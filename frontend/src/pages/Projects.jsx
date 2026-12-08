import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, KIND_CLS, RETENTION, TIER } from "../api.js";
import { hasRole, useAuth } from "../auth.jsx";
import { scoreTone } from "../colors.js";
import { Loading, PhaseBar } from "../components/common.jsx";
import KbLine from "../components/KbLine.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import NewProject from "../components/NewProject.jsx";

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
          <span style={{ fontSize: "var(--fs-3)", fontWeight: 700 }}>{p.service}</span>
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
        <span className="mono" style={{ fontSize: "var(--fs-2)", fontWeight: 700, color: scoreColor }}>{p.posture_score ?? "—"}</span>
        {p.open_confirmations > 0 && <span className="chip c-a">待你确认 {p.open_confirmations}</span>}
        {["due_soon", "due"].includes(p.retention_state) && (
          <span className={`chip ${RETENTION[p.retention_state].cls}`} title={`到期日 ${p.deletion_due_on}`}>
            {p.retention_state === "due" ? "保留期已到期" : `${p.days_to_deletion} 天后到期`}
          </span>
        )}
      </div>
    </Link>
  );
}

export default function Projects() {
  const { user } = useAuth();
  const [params] = useSearchParams();   // 项目栏“＋ 新建项目”带 ?new=1 进来直接打开立项（A37）
  const [creating, setCreating] = useState(params.get("new") === "1" && hasRole(user, "project_lead"));
  const [projects, setProjects] = useState(null);
  const [confs, setConfs] = useState([]);
  const [error, setError] = useState(null);

  const load = () => Promise.all([api.projects(), api.confirmations()])
    .then(([p, c]) => { setProjects(p); setConfs(c); })
    .catch(setError);
  useEffect(() => { load(); }, []);

  if (!projects) return <Loading error={error} />;
  const lead = hasRole(user, "project_lead");

  return (
    <>
      <PageHeader cap={`交付 · ${projects.length} 个进行中项目`} title="我的项目">
        {lead
          ? <button className="btnp" disabled={creating} onClick={() => setCreating(true)}>＋ 新建项目</button>
          : <button className="btnp" disabled title="立项需要“咨询业务负责人”角色">＋ 新建项目</button>}
      </PageHeader>
      <div className="grid-main">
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
        <section id="confirm" className="pnl pad" aria-label="待我确认">
          <div className="sb"><h2 className="h2">待我确认</h2><span className="mono" style={{ color: "var(--amber)" }}>{confs.length}</span></div>
          <ul className="lst">
            {confs.map((c) => (
              <li key={c.id} style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                <div className="sb"><span className={`chip ${KIND_CLS[c.kind] || "c-n"}`}>{c.kind}</span><span className="sub">{c.project_code} · {c.agent}</span></div>
                <Link to={`/project/${encodeURIComponent(c.project_code)}`} style={{ color: "var(--tx)", textDecoration: "none" }}>{c.title}</Link>
              </li>
            ))}
            {confs.length === 0 && <li className="sub">没有待确认事项</li>}
          </ul>
        </section>
      </div>
    </>
  );
}
