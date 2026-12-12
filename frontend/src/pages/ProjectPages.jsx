// 项目内各页（四期 A37，docs/交付链输入输出方案.md 8.1）：项目栏（左）+ 页面（右）。项目栏放全景、“输入 → 需求 → 分析 → 输出”
// 竖向交付链、八份交付件、调研助手、设置，取代 A25② 的横向五导航；各页复用已有面板组件。
// 条目上的“⌖ 全景”回全景并带 focus（节点 id 与 GET .../panorama 一致）。调研助手全屏单开（现场用），交付件页挂在“输出”下。
import { useCallback, useEffect, useState } from "react";
import { Link, Outlet, useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { LoadFail, ProjectLoading, useFails } from "../components/common.jsx";
import { PageHeader, RelLink } from "../components/kit.jsx";
import CockpitDesk from "../components/CockpitDesk.jsx";
import StepHead from "../components/StepHead.jsx";
import { DocsTable } from "../components/DocsBoard.jsx";
import Closeout, { closeTab } from "../components/Closeout.jsx";
import Retention from "../components/Retention.jsx";
import Survey from "../components/Survey.jsx";
import MeetingTabs, { MIDTERM, REVIEW } from "../components/MeetingTabs.jsx";
import { blockedReason, can } from "../allowed.js";
import { notifyTodos, outputCounts } from "../cockpit/view.js";
import { stepName } from "../cockpit/navTree.js";
import { EmptyState } from "../components/kit.jsx";
import { delivName } from "../delivNames.js";   // 六期 #920：界面只写中文名

const base = (code) => `/project/${encodeURIComponent(code)}`;

export function LocateLink({ code, node }) {
  return <Link className="locate" to={`${base(code)}?focus=${encodeURIComponent(node)}`} title="回驾驶舱并高亮这个节点">⌖ 驾驶舱</Link>;
}

// 六期 #919（#910 A8、v4 P06）：交付件面包屑逐段可点；从任务卡进来（?from=tasks）前面加“我的任务 / 签署与确认”
function DelivCrumb({ code, dcode }) {
  const [params] = useSearchParams();
  const fromTasks = params.get("from") === "tasks";
  const here = `${base(code)}/deliverables/${dcode}${fromTasks ? "?from=tasks" : ""}`;
  // 六期 A157（CS19）：上一份 / 下一份按项目里交付件的顺序；取不到只是少两个链接，不影响页面（可忽略）
  const [list, setList] = useState([]);
  useEffect(() => {
    let live = true;
    api.project(code).then((p) => live && setList(p.deliverables.filter((d) => !d.dropped).map((d) => d.code))).catch(() => {});
    return () => { live = false; };
  }, [code]);
  const cur = decodeURIComponent(dcode), i = list.indexOf(cur);
  const to = (c) => `${base(code)}/deliverables/${encodeURIComponent(c)}`;
  return (
    <nav className="sub" aria-label="面包屑">
      {fromTasks && <><Link to="/my-tasks">我的任务</Link> / <Link to="/my-tasks">签署与确认</Link> / </>}
      <Link to={base(code)}>{code}</Link> / <Link to={`${base(code)}/docs`}>交付管理 › 交付件</Link> / <Link to={here}>{delivName(decodeURIComponent(dcode))}</Link>
      {i > 0 && <> · <Link to={to(list[i - 1])}>上一份</Link></>}
      {i >= 0 && i < list.length - 1 && <> · <Link to={to(list[i + 1])}>下一份</Link></>}
    </nav>
  );
}

// 页面（项目栏在左栏里，五期 A51）；交付件页（/deliverables/Dx）面包屑显示 项目 / 交付管理 › 交付件 / 中文名（六期 A127；示意 54 v4 不显示内部编号）
export function ProjectLayout() {
  const { code } = useParams();
  const { pathname } = useLocation();
  const dcode = pathname.match(/\/deliverables\/([^/]+)/)?.[1];
  // 负责人 11-28：立项后第一件事是配人。项目经理进项目时若项目里只有他一人，各页顶部都提示（谁立的项都一样）
  const { user } = useAuth();
  const [alone, setAlone] = useState(false);
  const [strict, setStrict] = useState(false);
  useEffect(() => {
    let live = true;
    setAlone(false);
    api.members(code).then((ms) => {
      if (live) setAlone(ms.length === 1 && ms[0].username === user?.username && ms[0].project_role === "manager");
    }).catch(() => {});   // 可忽略：只是“待配成员”提示条，取不到就不显示，不影响页面功能和权限
    return () => { live = false; };
  }, [code, user?.username]);
  // issue 1223（54-v4 STRICTBAR）：严格档项目每页顶部一条提示条；只是提示，取不到项目就不显示，各页自己的严格档拦截照旧
  useEffect(() => {
    let live = true;
    setStrict(false);
    api.project(code).then((p) => { if (live) setStrict(p?.tier === "strict"); }).catch(() => {});
    return () => { live = false; };
  }, [code]);
  const onSettings = pathname.endsWith("/settings");
  return (
    <div className="proj-in">
      {strict && (
        <div className="sbn" role="note" aria-label="严格档提示">
          <span className="chip c-v">严格档 · 只收摘要卡</span>
          <span className="sub">资料不出客户现场；本页只显示客户书面同意后的去标识摘要卡内容，单位、部门、系统一律用占位符（【单位A】【部门1】【系统1】）</span>
        </div>
      )}
      {alone && !onSettings && (
        <div className="note-amber" role="status" aria-label="待配项目成员">
          这个项目还没有其他成员，<Link to={`${base(code)}/settings?new=1`}>先去设置里勾选项目成员</Link>，再开始启动包。
        </div>
      )}
      {dcode && <DelivCrumb code={code} dcode={dcode} />}
      {/* issue 1233：工序页横切页头（三态、页头三格、还不能开始、重新打开）；不是工序页不显示 */}
      <StepHead code={code} seg={pathname.split("/")[3] || ""} />
      <Outlet />
    </div>
  );
}

export function useProject(code) {
  const [p, setP] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => { setError(null); api.project(code).then(setP).catch(setError); }, [code]);
  useEffect(load, [load]);
  return { p, error, load };
}

export const head = (p, title) => <PageHeader cap={`${p.code} · ${p.industry} · 阶段 ${p.phase_name}`} title={`${title} · ${p.service}`} />;

// 六期 去老代码⑥（issue 924）：启动会 › 会议 = 会议四页签（A128，会议模式 / 纪要 / 回收 / 意见），替换四期需求页；
// 需求页里待确认的客户要求与变更单挪到 交付管理 › 变更（ScopeAsks）。
// #1146：中期汇报、方案评审、结项汇报、月度例会同一套四页签（54-v4 n3-meet / n4-meet / n5-meet / mm）
const MEETINGS = {
  "n1-meet": { kind: "kickoff", title: "启动会" },
  "n3-meet": { src: MIDTERM, title: "中期汇报会", rel: [["n3-report", "差距分析报告（回写）"], ["change", "变更登记册"]] },
  "n4-meet": { src: REVIEW, title: "方案评审会", rel: [["n4-plan", "方案与制度"], ["change", "变更登记册"]] },
  "n5-meet": { kind: "closing", title: "结项汇报会", rel: [["n5-close", "收尾 › 验收对照"], ["change", "变更登记册"]] },
  mm: { kind: "monthly", title: "月度例会", rel: [["plan", "主计划"], ["change", "变更登记册"]] },
};

export function MeetingPage({ code, seg = "n1-meet" }) {
  const { p, error, load } = useProject(code);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const cfg = MEETINGS[seg] || MEETINGS["n1-meet"];
  return (
    <>
      {head(p, stepName(seg, p.depth) || cfg.title)}
      <MeetingTabs key={seg} code={p.code} kind={cfg.kind} src={cfg.src} title={cfg.title} strict={p.tier === "strict" && seg === "n1-meet"} onChanged={() => { load(); notifyTodos(); }} />
      {cfg.rel && (
        <div className="row mt8" aria-label="相关">
          {cfg.rel.map(([to, label]) => <RelLink key={to} to={`${base(p.code)}/${to}`}>{label}</RelLink>)}
        </div>
      )}
    </>
  );
}

// issue 1229：交付件总表（54-v4 P.docs）替代旧的按阶段列表；关口合签（A76）与阶段包导出保留。
export function OutputPage({ code, bare = false }) {   // bare：嵌在交付管理 › 交付件里，不另出页头（六期 A171）
  const { p, error, load } = useProject(code);
  const [out, setOut] = useState(null);
  const [msg, setMsg] = useState("");
  const { bad, load: track } = useFails();
  const loadOut = useCallback(() => { track("out", api.outputs(code), setOut); }, [code, track]);
  useEffect(loadOut, [loadOut]);
  const [gates, setGates] = useState([]);   // 五期 A76：按关口合签
  const loadGates = useCallback(() => { track("gates", api.gateSigns(code), (r) => setGates(r.gates || [])); }, [code, track]);
  useEffect(loadGates, [loadGates]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const signed = p.deliverables.filter((d) => d.status === "signed" && !d.dropped);
  const exportStage = (stage) => {
    setMsg("");
    api.exportStage(p.code, stage).then((r) => setMsg(`已导出 ${r.name}`)).catch((e) => setMsg(e.message || "导出失败"));
  };
  return (
    <>
      {!bare && head(p, "输出")}
      {bad.out && <LoadFail what="按阶段的交付清单" onRetry={loadOut} />}
      {bad.gates && <LoadFail what="待签署的关口" onRetry={loadGates} />}
      <CockpitDesk code={p.code} seg="output" counts={outputCounts(p)} gates={gates}
        onSigned={() => { loadGates(); load(); loadOut(); notifyTodos(); }}
        records={{ title: "签署记录", n: signed.length, body: (
          <ul className="lst">
            {signed.map((d) => <li key={d.code} className="sb"><span>{delivName(d.code, d.title)}</span><span className="chip c-g">已冻结</span></li>)}
            {signed.length === 0 && <li><EmptyState title="还没有已签署的交付件">交付件过了质量门禁后，在上方签署。</EmptyState></li>}
          </ul>
        ) }}>
      <DocsTable p={p} out={out} msg={msg} onExportStage={exportStage} />
      </CockpitDesk>
    </>
  );
}

// 结项汇报 › 收尾（示意 54 v4）：一个对象四步，验收 → 复盘 → 归档 → 处置（处置最后做：去标识候选要先从资料里取）。
// 验收对照、签字凭证、复盘在结项清单里，归档与处置在保留期里（原挂在设置页，挪到这里）
// 六期 #1230：四个页签（验收 → 复盘 → 归档 → 处置），?tab= 直达；保留期与删除只在“处置”页签
export function ClosePage({ code }) {
  const { p, error, load } = useProject(code);
  const [params] = useSearchParams();
  const tab = closeTab(params.get("tab"));
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  return (
    <>
      {head(p, stepName("n5-close", p.depth))}
      <Closeout p={p} onChange={load} tab={tab} />
      {tab !== "dispose" ? null : can(p, "manage") ? <Retention p={p} onChange={load} /> : (
        <details className="pnl pad" aria-label="项目经理专属设置">
          <summary>保留期与删除（项目经理处理）</summary>
          <div className="sub" role="note">{blockedReason(p, "manage")}</div>
          <Retention p={p} onChange={load} />
        </details>
      )}
    </>
  );
}

// 调研助手全屏：不带侧栏和项目导航，现场用
export function SurveyFull({ code }) {
  const { p, error, load } = useProject(code);
  const navigate = useNavigate();
  const location = useLocation();
  // 六期 A157（CS20）：从访谈计划、交付件进来的回到来源页；直接打开（没有应用内历史）才回现场访谈页
  const back = (e) => { if (location.key !== "default") { e.preventDefault(); navigate(-1); } };
  if (!p) return <div className="full"><ProjectLoading code={code} error={error} onRetry={load} /></div>;
  return (
    <div className="full">
      <div className="sb"><Link className="sub" to={`${base(p.code)}/n2-run`} onClick={back}>← 返回 {p.code} · 现场访谈 › 现场</Link><span className="cap">{p.service}</span></div>
      <Survey code={p.code} tier={p.tier} />
    </div>
  );
}

// 六期 A127：工序树里页面还没上线的子项（A128 起陆续替换）。现场子项给调研助手入口（全屏，现场用）
export function StepPending({ code }) {
  const { p, error, load } = useProject(code);
  const { pathname } = useLocation();
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const seg = pathname.split("/")[3] || "";
  const name = stepName(seg, p.depth) || seg;
  return (
    <>
      {head(p, name)}
      <div className="pnl pad" role="status" aria-label="待上线">
        本页随六期后续工作项上线。
        {seg === "n2-run" && <> 现场访谈先用 <Link to={`${base(p.code)}/survey`}>调研助手 ⤢</Link>。</>}
      </div>
    </>
  );
}
