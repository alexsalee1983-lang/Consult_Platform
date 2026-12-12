import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, RETENTION, TIER } from "../api.js";
import { hasRole, useAuth } from "../auth.jsx";
import { canSee } from "../visibility.js";
import { Loading } from "../components/common.jsx";
import { LIGHT_NAME, Radar } from "../components/charts.jsx";
import { kbLineLink } from "../kbWritable.js";
import KbLine from "../components/KbLine.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import NewProject from "../components/NewProject.jsx";
import Practice from "../components/Practice.jsx";
import TeamLoad from "../components/TeamLoad.jsx";
import Deletions from "./Deletions.jsx";
import Portfolio from "./Portfolio.jsx";

const LIGHT_CLS = { ok: "l-ok", y: "l-y", r: "l-r", g: "l-g" };
const md = (d) => (d ? d.slice(5) : "");

// 六期 #1149 D13（总成 v2 第五节、54-v4 PCARD）：一个项目一张卡——概况一行（总灯、当前阶段、下一场客户会）、
// 五灯小雷达、主要问题按“客户 / 我方 / 知识”分（每类最多两条、红在前，点一条直达处理页）、下一关口与知识一行。
// 数据只取 GET /api/projects/{code}/health（五灯按已有数据现算，阈值待专家复核）；保留期到期提示仍在卡上。
function ProjectCard({ p }) {
  const tier = TIER[p.tier] || TIER.standard;
  const [h, setH] = useState(null);
  useEffect(() => {
    let live = true;
    Promise.resolve().then(() => api.projectHealth(p.code)).then((d) => live && setH(d)).catch(() => live && setH(null));
    return () => { live = false; };
  }, [p.code]);
  const base = `/project/${encodeURIComponent(p.code)}`;
  const to = (link) => (link === "kb" ? kbLineLink(h.kb) : `${base}/${link}`);
  const meet = h?.next_meeting;
  return (
    <article className="pnl pjc" aria-label={`项目 ${p.code}`}>
      <div className="row wrap">
        {h && <span className={`l ${LIGHT_CLS[h.light] || "l-g"}`} title={`总灯：${LIGHT_NAME[h.light] || ""}`} />}
        <Link to={base} className="pjn"><b className="mono">{p.code}</b> <span style={{ fontWeight: 700 }}>{p.service}</span></Link>
        <span className={`chip ${tier.cls}`}>{tier.label}</span>
        {p.expert_pending?.length > 0 && (
          <span className="chip c-c" title={`公开方法版，待专家复核：${p.expert_pending.join("、")}`}>待专家复核</span>
        )}
        <span className="f1" />
        <span className="sub">当前</span><span>{p.phase_name}阶段 · 第 {p.week} / {p.total_weeks} 周</span>
        <span className="sub" style={{ marginLeft: 10 }}>下一场客户会</span>
        {meet ? <Link to={`${base}/${meet.page}`} aria-label="下一场客户会">{md(meet.date)} {meet.name}</Link> : <span>—</span>}
        {["due_soon", "due"].includes(p.retention_state) && (
          <span className={`chip ${RETENTION[p.retention_state].cls}`} title={`到期日 ${p.deletion_due_on}`}>
            {p.retention_state === "due" ? "保留期已到期" : `${p.days_to_deletion} 天后到期`}
          </span>
        )}
      </div>
      <div className="pjb">
        <div>{h ? <Radar items={h.lights} label={`${p.code} 五灯：${h.lights.map((x) => `${x.axis}${LIGHT_NAME[x.light]}`).join("、")}`} />
          : <div className="sub">五灯计算中</div>}</div>
        <div className="mw0">
          <div className="sub" style={{ marginBottom: 6 }} title="按客户侧、我方、知识分列，每类最多两条，红灯在前；点一条直达处理页面">主要问题</div>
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
      <PageHeader cap={`交付 · ${projects.length} 个进行中项目`} title="我的项目" desc="只列你参与的项目；点进去落到驾驶舱（会议时间线）">
        {/* 六期 A139：左栏不再单列项目总览；A140 改成页内“项目列表 / 项目总览”页签前，负责人先从这里进 */}
        {lead && <Link className="btn" to="/portfolio">项目总览</Link>}
        {lead
          ? <button className="btnp" disabled={creating} onClick={() => setCreating(true)}>＋ 新建项目</button>
          : <button className="btnp" disabled title="立项需要“咨询业务负责人”角色">＋ 新建项目</button>}
      </PageHeader>
      <div className="col g12 mw0">
        {creating && <NewProject onClose={() => { setCreating(false); load(); }} />}
        {projects.length > 0
          ? <div className="sb sub" style={{ padding: "0 4px" }}><span>项目 · 五灯 · 主要问题（有红灯的排在前面）</span><span>点击进入项目驾驶舱</span></div>
          : lead
            ? <EmptyState title="还没有项目" action={!creating && <button className="btnp" onClick={() => setCreating(true)}>＋ 新建项目</button>}>
                你是咨询业务负责人，可以立项；立项后把项目经理和顾问加入项目。
              </EmptyState>
            : <EmptyState title="你还不是任何项目的成员，请项目经理把你加入">加入后项目会出现在这里，点进去就是项目驾驶舱。</EmptyState>}
        {projects.map((p) => <ProjectCard key={p.code} p={p} />)}
        <div className="sub" style={{ padding: "4px" }}>严格档项目的资料不出客户现场，平台只接收客户书面同意后的去标识摘要卡。</div>
      </div>
      {canSee(user, "teamLoad") && <TeamLoad />}
      <Practice />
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
