// 项目内各页（四期 A37，docs/交付链输入输出方案.md 8.1）：项目栏（左）+ 页面（右）。项目栏放全景、“输入 → 需求 → 分析 → 输出”
// 竖向交付链、八份交付件、调研助手、设置，取代 A25② 的横向五导航；各页复用已有面板组件。
// 条目上的“⌖ 全景”回全景并带 focus（节点 id 与 GET .../panorama 一致）。调研助手全屏单开（现场用），交付件页挂在“输出”下。
import { Fragment, useCallback, useEffect, useState } from "react";
import { Link, Outlet, useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { api, DELIV_STATUS } from "../api.js";
import { useAuth } from "../auth.jsx";
import AnalysisDesk from "../components/AnalysisDesk.jsx";
import { LoadFail, ProjectLoading, useFails } from "../components/common.jsx";
import { PageHeader, RelLink } from "../components/kit.jsx";
import CockpitDesk from "../components/CockpitDesk.jsx";
import Evidence from "../components/Evidence.jsx";
import Closeout from "../components/Closeout.jsx";
import Retention from "../components/Retention.jsx";
import SelfEval from "../components/SelfEval.jsx";
import StrictCards from "../components/StrictCards.jsx";
import Survey from "../components/Survey.jsx";
import InterviewPlan from "../components/InterviewPlan.jsx";
import OnsiteDaily from "../components/OnsiteDaily.jsx";
import MeetingTabs, { MIDTERM, REVIEW } from "../components/MeetingTabs.jsx";
import Tradeoffs from "../components/Tradeoffs.jsx";
import { canPersist } from "../survey/draft.js";
import { blockedReason, can } from "../allowed.js";
import { inputCounts, notifyTodos, outputCounts } from "../cockpit/view.js";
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

// 输入页分层（A71，负责人 12-02）：合同 → [调研包已发布] → 场前回收 → 现场访谈，有先后。
// 调研包是输出（交付件），这里只当关口显示：未发布时场前自评、现场填答都不能开始（A59）。
// 顶部流程条看进度，下面按层竖排；合同核对完、授权签齐后第 1 层收起成摘要。只算状态，不改各层接口。
export function inputStages({ intake, evs, packs, d2, selfevals, strict }) {
  const card = intake?.card;
  const miss = intake?.gate1?.missing || [];
  let c;
  if (intake && !intake.intake) c = { st: "done", tip: "旧流程项目 · 要点在启动包表单" };
  else if (!intake) c = { st: "todo", tip: "读取中" };
  else if (card?.status === "checked") c = miss.length ? { st: "doing", tip: `已核对 · 关口 1 还差 ${miss.length} 项` } : { st: "done", tip: `v${card.version} 已核对 · 授权已签` };
  else if (card?.status === "extracting") c = { st: "doing", tip: "正在抽取要点" };
  else if (card) c = { st: "doing", tip: "要点卡待核对" };
  else c = { st: "todo", tip: strict ? "待手填要点卡" : "待上传合同" };
  const pub = d2 && !d2.error;
  const g = pub ? { st: "done", tip: `${d2.code} · ${d2.questions?.length || 0} 题` } : { st: "todo", tip: "未发布" };
  const list = evs || [];
  const docs = list.filter((e) => e.kind === "document").length;
  const notes = list.filter((e) => e.kind === "interview" || e.kind === "observation").length;
  const live = (selfevals || []).filter((x) => x.status !== "superseded");
  const imp = live.filter((x) => x.status === "imported").length;
  let v;
  if (strict) v = { st: "doing", tip: "严格档 · 只收摘要卡" };
  else if (live.length && imp === live.length) v = { st: "done", tip: `资料 ${docs} · 自评答卷 ${imp} / ${live.length}` };
  else if (docs || live.length) v = { st: "doing", tip: `资料 ${docs} · 自评答卷 ${imp} / ${live.length}` };
  else v = { st: "todo", tip: "待交资料、发自评包" };
  const back = (packs || []).reduce((n, k) => n + (k.returned || 0), 0);
  const s = back || notes ? { st: "doing", tip: `现场答卷回传 ${back} 次 · 纪要 ${notes}` }
    : { st: "todo", tip: pub ? "待现场访谈" : "待调研包发布" };
  return {
    gate: { key: "d2", name: "调研包", ...g },
    stages: [
      { key: "contract", n: 1, name: "合同", title: "合同要点卡与授权", out: "范围、不包含项、档位 → 启动包与立项设置", ...c },
      { key: "prep", n: 2, name: "场前回收", title: strict ? "去标识摘要卡" : "客户资料与自评答卷", out: "资料预填与自评答案 → 答案池，自评收回后生成现场议程", ...v },
      { key: "onsite", n: 3, name: "现场访谈", title: "调研助手（纪要在回收补录）", out: "现场答卷与纪要 → 答案池 → 调研事实清单", ...s },
    ],
  };
}

const EV_KIND = { document: "资料", interview: "访谈纪要", observation: "现场观察" };
const STAGE_CHIP = { done: ["c-g", "已完成"], doing: ["c-a", "进行中"], todo: ["c-n", "未开始"] };

function Stage({ s, last, aside, children }) {
  const [cls, label] = STAGE_CHIP[s.st];
  return (
    <section className={`in-stage in-${s.st}`} id={`stage-${s.key}`} aria-label={`第 ${s.n} 层 · ${s.name}`}>
      <div className="in-stage-rail"><span className="in-stage-num mono">{s.st === "done" ? "✓" : s.n}</span>{!last && <span className="in-stage-line" />}</div>
      <div className="in-stage-main">
        <div className="in-stage-hd">
          <div>
            <div className="cap">第 {s.n} 层 · {s.name}</div>
            <h2 className="h2 in-stage-ttl">{s.title} <span className={`chip ${cls}`}>{label}</span></h2>
          </div>
          <div className="in-stage-out sub">{s.tip}<br />产出：{s.out}</div>
        </div>
        {aside}
        {children}
      </div>
    </section>
  );
}

export function InputPage({ code }) {
  const { p, error, load } = useProject(code);
  const [evs, setEvs] = useState(null);
  const [intake, setIntake] = useState(null);
  const [packs, setPacks] = useState(null);
  const [d2, setD2] = useState(null);
  const [selfevals, setSelfevals] = useState(null);
  const { bad, load: track } = useFails();
  const loadEvs = useCallback(() => { track("evs", api.evidences(code), setEvs); }, [code, track]);
  const loadIntake = useCallback(() => { track("intake", api.intake(code), setIntake); }, [code, track]);
  const loadPacks = useCallback(() => {
    track("packs", api.surveyPacks(code), setPacks);
    track("selfevals", api.selfevalPacks(code), setSelfevals);
  }, [code, track]);
  useEffect(loadEvs, [loadEvs]);
  useEffect(loadIntake, [loadIntake]);
  useEffect(() => {
    loadPacks();
    api.d2Pack(code).then(setD2).catch((e) => setD2({ error: e.message }));   // 失败文案已在“先发布调研包”条里显示
  }, [code, loadPacks]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const strict = p.tier === "strict";
  const { gate, stages } = inputStages({ intake, evs, packs, d2, selfevals, strict });
  const [c, v, s] = stages;
  const card = intake?.card;
  const folded = c.st === "done" && card;
  const clarify = Object.values(card?.fields || {}).filter((f) => f.state === "clarify").length;
  const d2Link = `${base(p.code)}/deliverables/D2`;
  const needD2 = gate.st !== "done" && (
    <div className="note-amber" role="status">先发布调研包{d2?.error ? `：${d2.error}` : ""}。<Link to={d2Link}>去调研包</Link></div>
  );
  const items = (kinds) => (evs || []).filter((e) => kinds.includes(e.kind));
  const reload = () => { load(); loadEvs(); };
  return (
    <>
      {head(p, "输入")}
      {bad.evs && <LoadFail what="回收记录" onRetry={loadEvs} />}
      {bad.intake && <LoadFail what="合同与立项资料" onRetry={loadIntake} />}
      {(bad.packs || bad.selfevals) && <LoadFail what="调研包与场前自评" onRetry={loadPacks} />}
      <CockpitDesk code={p.code} seg="input" counts={inputCounts(stages, gate)}
        records={{ title: "回收记录", n: (evs || []).length, body: (
          <ul className="lst">
            {(evs || []).map((e) => <li key={e.id} className="sb"><span>{e.title || e.filename || `资料 ${e.id}`}</span><span className="sub">{EV_KIND[e.kind] || e.kind}</span></li>)}
            {!bad.evs && (evs || []).length === 0 && <li><EmptyState title="还没有收到资料或纪要">在上方上传资料，或在会议页确认纪要。</EmptyState></li>}
          </ul>
        ) }}>
      <nav className="in-flow pnl" aria-label="输入分层">
        {stages.map((x, i) => (
          <Fragment key={x.key}>
            {i === 1 && (
              <>
                <span className="in-flow-arrow" aria-hidden="true">→</span>
                <Link className={`in-flow-gate in-${gate.st}`} to={d2Link} title="调研包在交付件里生成，项目经理签署后发布">
                  <span className="mono">{gate.st === "done" ? "✓" : "!"}</span><span><b>{gate.name}</b><span className="sub">{gate.tip}</span></span>
                </Link>
              </>
            )}
            {i > 0 && <span className="in-flow-arrow" aria-hidden="true">→</span>}
            <a className={`in-flow-step in-${x.st}`} href={`#stage-${x.key}`}>
              <span className="in-stage-num mono">{x.st === "done" ? "✓" : x.n}</span>
              <span><b>{x.name}</b><span className="sub">{x.tip}</span></span>
            </a>
          </Fragment>
        ))}
      </nav>

      <Stage s={c} aside={<>
        {clarify > 0 && <div className="row"><Link className="rq-src" to={`${base(p.code)}/n1-meet`}>启动会 · 待澄清 {clarify} 项 ⤵</Link></div>}
        {/* 六期 #1147：合同要点卡与授权台账、项目画像的维护处在 立项 › 合同，这里只看摘要 */}
        <div className="in-stage-sum pnl">
          {folded && (
            <div className="in-kv-grid">
              {(intake.fields || []).slice(0, 6).map((f) => (
                <div key={f.key} className="in-kv-tile"><span className="sub">{f.name}</span><div className="in-kv-v">{card.fields[f.key]?.value || "—"}</div></div>
              ))}
            </div>
          )}
          <RelLink to={`${base(p.code)}/p0-contract`}>{folded ? "立项 › 合同（要点卡与授权台账）" : "去 立项 › 合同 核对要点卡、登记授权"}</RelLink>
        </div>
      </>} />

      <Stage s={v} aside={<>
        {!strict && intake?.data_refusal && <div className="note-amber" role="status">先完成第 1 层：{intake.data_refusal}</div>}
        {needD2}
      </>}>
        {strict ? <StrictCards code={p.code} onChange={load} /> : (
          <>
            <Evidence code={p.code} strict={strict} only="document" items={items(["document"])} onChange={reload} />
            {canPersist(p.tier) && packs && <SelfEval code={p.code} packs={packs} />}
          </>
        )}
      </Stage>

      <Stage s={s} last aside={needD2}>
        <InterviewPlan code={p.code} />
        <div className="pnl pad" aria-label="调研助手">
          <ol className="in-steps">
            <li><b>快速确认</b><span className="sub">资料与自评已答的，现场只核一句</span></li>
            <li><b>议程</b><span className="sub">矛盾、不清楚、开放题</span></li>
            <li><b>补问</b><span className="sub">证据不足的当场追问</span></li>
            <li><b>回传</b><span className="sub">现场答卷进答案池</span></li>
          </ol>
          <div className="sb">
            <Link className="btnp lnkb" to={`${base(p.code)}/survey`}>打开调研助手 ⤢</Link>
            <LocateLink code={p.code} node="client:evidence" />
          </div>
        </div>
        {/* 六期 #1147：纪要与观察的补录在 现场访谈 › 回收 */}
        <div className="row"><RelLink to={`${base(p.code)}/n2-back?tab=obs`}>现场访谈 › 回收（纪要与观察、访谈后待确认）</RelLink></div>
      </Stage>
      </CockpitDesk>
    </>
  );
}

// 分析页 = 专家判断台（五期 A74）+ 方案取舍（六期 A114）：六类判断 + 签调研事实清单与差距分析报告；成熟度图在差距分析报告页
export function AnalysisPage({ code }) {
  const { p, error, load } = useProject(code);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  return (
    <>
      {head(p, "分析")}
      {/* 六期 #1147：访谈后待确认搬到 现场访谈 › 回收，差距判定清单搬到 中期汇报 › 报告 › 判定例外 */}
      <div className="row mb8">
        <RelLink to={`${base(p.code)}/n2-back?tab=follow`}>现场访谈 › 回收 › 访谈后待确认</RelLink>
        <RelLink to={`${base(p.code)}/n3-report?tab=judge`}>中期汇报 › 报告 › 判定例外</RelLink>
      </div>
      <AnalysisDesk code={p.code} />
      <Tradeoffs code={p.code} />
    </>
  );
}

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

const FORMAT = { docx: "Word", pptx: "PPT", xlsx: "Excel", platform: "平台内" };

// 四期 A33：输出页按阶段列各交付件输出包（组件清单来自产品配置），已签署的给只读查看；每个阶段一键导出阶段包（未签署带“草稿”水印）。
function Components({ items }) {
  return (
    <div className="row" style={{ flexWrap: "wrap", gap: 4, marginTop: 4 }}>
      {items.map((x) => (
        <span key={x.id} className="chip" title={`${x.client_signs ? "客户签字" : "内部"}${x.default ? "" : " · 可选"}`}>
          {x.name} · {FORMAT[x.format] || x.format}{x.default ? "" : "（可选）"}
        </span>
      ))}
    </div>
  );
}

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
  const status = Object.fromEntries(p.deliverables.map((d) => [d.code, d.status]));
  const signed = p.deliverables.filter((d) => d.status === "signed" && !d.dropped);
  const stages = out?.stages?.length ? out.stages
    : [{ stage: "", deliverables: p.deliverables.map((d) => ({ ...d, components: [], signed: d.status === "signed" })) }];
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
      <div className="grid-main">
        <section className="pnl pad" aria-label="交付件">
          <h2 className="h2">交付件</h2>
          {msg && <div className="sub" role="status">{msg}</div>}
          {stages.map((st) => (
            <Fragment key={st.stage || "all"}>
              {st.stage && (
                <div className="sb" style={{ marginTop: 12 }}>
                  <h3 className="h2">{st.stage}</h3>
                  <button type="button" className="btn" onClick={() => exportStage(st.stage)}>导出阶段包</button>
                </div>
              )}
              <ul className="lst">
                {st.deliverables.map((d) => {
                  const s = DELIV_STATUS[status[d.code] ?? d.status] || DELIV_STATUS.not_started;
                  return (
                    <li key={d.code}>
                      <div className="sb">
                        <Link to={`${base(p.code)}/deliverables/${d.code}`} style={{ color: "var(--tx)", textDecoration: "none" }}>
                          {delivName(d.code, d.title)}
                          {d.signed && <span className="sub" style={{ marginLeft: 8 }}>只读查看</span>}
                        </Link>
                        <span className="row"><span className={`chip ${s.cls}`}>{s.label}</span><LocateLink code={p.code} node={`deliv:${d.code}`} /></span>
                      </div>
                      {d.components?.length > 0 && <Components items={d.components} />}
                    </li>
                  );
                })}
              </ul>
            </Fragment>
          ))}
          {out?.closeout?.length > 0 && (
            <>
              <h3 className="h2" style={{ marginTop: 12 }}>结项复盘</h3>
              <Components items={out.closeout} />
            </>
          )}
        </section>
      </div>
      </CockpitDesk>
    </>
  );
}

// 结项汇报 › 收尾（示意 54 v4）：一个对象四步，验收 → 复盘 → 归档 → 处置（处置最后做：去标识候选要先从资料里取）。
// 验收对照、签字凭证、复盘在结项清单里，归档与处置在保留期里（原挂在设置页，挪到这里）
export function ClosePage({ code }) {
  const { p, error, load } = useProject(code);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  return (
    <>
      {head(p, stepName("n5-close", p.depth))}
      <Closeout p={p} onChange={load} />
      {can(p, "manage") ? <Retention p={p} onChange={load} /> : (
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

// 六期 A130：现场访谈 › 现场——调研助手入口（全屏，现场用）+ 驻场日报（驻场期间替代周报）
export function OnsiteRunPage({ code }) {
  const { p, error, load } = useProject(code);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  return (
    <>
      {head(p, stepName("n2-run", p.depth))}
      <div className="pnl pad mb12" role="note">现场访谈与观察用 <Link to={`${base(p.code)}/survey`}>调研助手 ⤢</Link>（全屏，现场用）。</div>
      <OnsiteDaily code={p.code} base={base(p.code)} />
    </>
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
