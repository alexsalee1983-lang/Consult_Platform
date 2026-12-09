// 项目内各页（四期 A37，docs/交付链输入输出方案.md 8.1）：项目栏（左）+ 页面（右）。项目栏放全景、“输入 → 需求 → 分析 → 输出”
// 竖向交付链、D1～D8、调研助手、设置，取代 A25② 的横向五导航；各页复用已有面板组件。
// 条目上的“⌖ 全景”回全景并带 focus（节点 id 与 GET .../panorama 一致）。调研助手全屏单开（现场用），交付件页挂在“输出”下。
import { Fragment, useCallback, useEffect, useState } from "react";
import { Link, Outlet, useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { api, DELIV_STATUS } from "../api.js";
import { useAuth } from "../auth.jsx";
import AnalysisDesk from "../components/AnalysisDesk.jsx";
import GapJudgement from "../components/GapJudgement.jsx";
import { LoadFail, ProjectLoading, useFails } from "../components/common.jsx";
import { PageHeader } from "../components/kit.jsx";
import Closeout from "../components/Closeout.jsx";
import { ClientTemplate } from "../components/CompanyTemplates.jsx";
import CockpitDesk from "../components/CockpitDesk.jsx";
import Evidence from "../components/Evidence.jsx";
import Intake from "../components/Intake.jsx";
import ProjectProfile from "../components/ProjectProfile.jsx";
import Members from "../components/Members.jsx";
import FieldMatrix from "../components/FieldMatrix.jsx";
import KeyPersons from "../components/KeyPersons.jsx";
import PmLine from "../components/PmLine.jsx";
import PostInterview from "../components/PostInterview.jsx";
import Retention from "../components/Retention.jsx";
import SelfEval from "../components/SelfEval.jsx";
import StrictCards from "../components/StrictCards.jsx";
import Survey from "../components/Survey.jsx";
import InterviewPlan from "../components/InterviewPlan.jsx";
import Tradeoffs from "../components/Tradeoffs.jsx";
import { canPersist } from "../survey/draft.js";
import { blockedReason, can } from "../allowed.js";
import { custCounts, inputCounts, notifyTodos, outputCounts } from "../cockpit/view.js";
import { CLOSE_STEPS, DM_TABS, stepName } from "../cockpit/navTree.js";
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
  useEffect(() => {
    let live = true;
    setAlone(false);
    api.members(code).then((ms) => {
      if (live) setAlone(ms.length === 1 && ms[0].username === user?.username && ms[0].project_role === "manager");
    }).catch(() => {});   // 可忽略：只是“待配成员”提示条，取不到就不显示，不影响页面功能和权限
    return () => { live = false; };
  }, [code, user?.username]);
  const onSettings = pathname.endsWith("/settings");
  return (
    <div className="proj-in">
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

function useProject(code) {
  const [p, setP] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => { setError(null); api.project(code).then(setP).catch(setError); }, [code]);
  useEffect(load, [load]);
  return { p, error, load };
}

const head = (p, title) => <PageHeader cap={`${p.code} · ${p.industry} · 阶段 ${p.phase_name}`} title={`${title} · ${p.service}`} />;

// 输入页分层（A71，负责人 12-02）：合同 → [D2 调研包已发布] → 场前回收 → 现场访谈，有先后。
// D2 调研包是输出（交付件），这里只当关口显示：未发布时场前自评、现场填答都不能开始（A59）。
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
      { key: "onsite", n: 3, name: "现场访谈", title: "调研助手与纪要补录", out: "现场答卷与纪要 → 答案池 → 调研事实清单", ...s },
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
  const [params] = useSearchParams();
  const step = params.get("new") ? 2 : 0;          // 新建项目四步（六期 A100）：第 1 步在立项弹窗，第 2～4 步在这里
  const [evs, setEvs] = useState(null);
  const [intake, setIntake] = useState(null);
  const [packs, setPacks] = useState(null);
  const [d2, setD2] = useState(null);
  const [selfevals, setSelfevals] = useState(null);
  const [open, setOpen] = useState(null);         // 第 1 层展开；null = 按状态（已完成收起）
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
  const showContract = open ?? (step > 0 || !folded);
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
        {clarify > 0 && <div className="row"><Link className="rq-src" to={`${base(p.code)}/n1-meet#stage-clarify`}>需求 · 待澄清 {clarify} 项 ⤵</Link></div>}
        {folded && (
        <div className="in-stage-sum pnl">
          {!showContract && (
            <div className="in-kv-grid">
              {(intake.fields || []).slice(0, 6).map((f) => (
                <div key={f.key} className="in-kv-tile"><span className="sub">{f.name}</span><div className="in-kv-v">{card.fields[f.key]?.value || "—"}</div></div>
              ))}
            </div>
          )}
          <button className="btn sm" onClick={() => setOpen(!showContract)} aria-expanded={showContract}>{showContract ? "收起要点卡" : "展开要点卡与授权台账"}</button>
        </div>
      )}
      </>}>
        {showContract && <Intake code={p.code} step={step} onChange={loadIntake} />}
        <ProjectProfile code={p.code} />
      </Stage>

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
            <Link className="btnp" to={`${base(p.code)}/survey`} style={{ display: "inline-flex", alignItems: "center", textDecoration: "none" }}>打开调研助手 ⤢</Link>
            <LocateLink code={p.code} node="client:evidence" />
          </div>
        </div>
        {!strict && <Evidence code={p.code} strict={strict} only="note" items={items(["interview", "observation"])} onChange={reload} />}
      </Stage>
      </CockpitDesk>
    </>
  );
}

// 分析页 = 访谈后补充（六期 A110，有题才显示）+ 专家判断台（五期 A74）+ 方案取舍（六期 A114）：六类判断 + 签 D3/D4；成熟度图在 D4 交付件页
export function AnalysisPage({ code }) {
  const { p, error, load } = useProject(code);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  return (
    <>
      {head(p, "分析")}
      <PostInterview code={p.code} />
      <AnalysisDesk code={p.code} />
      <GapJudgement code={p.code} />
      <Tradeoffs code={p.code} />
    </>
  );
}

// 需求页（A37 新增）：客户和项目组“要什么、定了什么”。每条标来源与生效状态；所有入口进来的要求先回显确认再生效。
// 定制项沿用 A30 接口；修订指令、决定记录、变更单随 A33～A36 接口接入，先占位。
const CUST_CLS = { active: "c-g", used: "c-g", pending_pm: "c-a", proposed: "c-a", unacceptable: "c-r" };
const WAITING = ["proposed", "pending_pm"];

// 需求页分层（A72，负责人 12-02）：澄清 → 确认与归类 → 固定（D1 范围确认单），修订指令贯穿全程不分先后。
// 第 1 层题目由合同要点卡规则检查得出（A40），答案来自导入的会议纪要；只算状态，不改接口。
export function reqStages({ intake, questions, minutes, cust, d1 }) {
  const card = intake?.card;
  const r = minutes?.result;
  const answered = r ? r.filled.length + r.confirm.length : 0;
  const deflt = r ? r.defaulted.length : 0;
  let a;
  if (intake && !intake.intake) a = { st: "done", tip: "旧流程项目 · 要点在启动包表单" };
  else if (card?.status !== "checked") a = { st: "todo", tip: "待输入页核对合同要点卡" };
  else if (!questions) a = { st: "todo", tip: "读取中" };
  else if (!questions.length) a = { st: "done", tip: "合同要点无待澄清项" };
  else if (r && !r.pending.length) a = { st: "done", tip: `澄清题 ${questions.length} · 已答 ${answered} · 按默认写法 ${deflt}` };
  else a = { st: "doing", tip: `澄清题 ${questions.length} · 已答 ${answered}${minutes?.status && minutes.status !== "done" ? " · 纪要回填中" : ""}` };
  const items = cust || [];
  const wait = items.filter((i) => WAITING.includes(i.status)).length + (r ? r.confirm.length : 0);
  const live = items.filter((i) => i.status === "active" && !i.superseded).length;
  const orders = r ? r.change_orders.length : 0;
  const tip = `待你确认 ${wait} · 定制项 ${live} · 变更单 ${orders}`;
  const b = wait || orders ? { st: "doing", tip } : live || r ? { st: "done", tip } : { st: "todo", tip: "待澄清答案或客户要求" };
  const c = !d1 ? { st: "todo", tip: "本项目没有启动包" }
    : d1.status === "signed" ? { st: "done", tip: "启动包已签署 · 范围已固定" }
      : { st: ["drafting", "review"].includes(d1.status) ? "doing" : "todo", tip: `范围确认单 · ${DELIV_STATUS[d1.status]?.label || "未开始"}` };
  return [
    { key: "clarify", n: 1, name: "澄清", title: "合同缺口澄清", out: "答案回填 → 第 2 层", ...a },
    { key: "classify", n: 2, name: "确认与归类", title: "定制项、决定与变更单", out: "合同内 → 定制项 / 决定记录；合同外 → 变更单 → 交付件按 基线 ± 定制项 生成", ...b },
    { key: "fix", n: 3, name: "固定", title: "范围确认单", out: "客户签字后范围固定，之后的新要求走变更单 → 关口 1", ...c },
  ];
}

function Src({ to, children }) {
  return <Link className="rq-src" to={to}>{children} ⤴</Link>;
}

export function RequirementsPage({ code }) {
  const { p, error, load } = useProject(code);
  const [intake, setIntake] = useState(null);
  const [cust, setCust] = useState(null);
  const [stale, setStale] = useState({});
  const [orders, setOrders] = useState(null);     // A73 变更单（#668）；接口未上线时退回纪要回填里的草稿
  const [revs, setRevs] = useState(null);         // A73 修订指令四路
  const [decs, setDecs] = useState(null);         // A73 决定记录
  const [check, setCheck] = useState(null);
  const [minutes, setMinutes] = useState(null);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [more, setMore] = useState(false);
  const { bad, load: track } = useFails();
  const loadCust = useCallback(() => {
    track("cust", api.customizations(code), (d) => { setCust(d.items); setStale(d.needs_update || {}); });
    track("orders", api.changeOrders(code), (d) => setOrders(d.items));
    track("revs", api.revisionInstructions(code), setRevs);
    track("decs", api.decisions(code), (d) => setDecs(d.items));
  }, [code, track]);
  const loadMinutes = useCallback(() => { track("minutes", api.minutes(code), setMinutes); }, [code, track]);
  const loadIntake = useCallback(() => { track("intake", api.intake(code), setIntake); }, [code, track]);
  useEffect(loadCust, [loadCust]);
  useEffect(loadMinutes, [loadMinutes]);
  useEffect(loadIntake, [loadIntake]);
  const fields = intake?.card?.status === "checked" ? intake.card.fields : null;
  useEffect(() => {
    if (fields) api.contractCheck(code).then(setCheck).catch((e) => setMsg(e.message));
  }, [code, fields]);
  // 纪要回填是一次性后台任务：排队、运行中每 3 秒取一次，完成即停
  useEffect(() => {
    if (!minutes?.status || ["done", "failed", "dead"].includes(minutes.status)) return undefined;
    const t = setTimeout(loadMinutes, 3000);
    return () => clearTimeout(t);
  }, [minutes, loadMinutes]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const questions = fields ? check?.questions || null : null;
  const d1 = p.deliverables.find((d) => d.code === "D1");
  const [s1, s2, s3] = reqStages({ intake, questions, minutes, cust, d1 });
  const r = minutes?.result;
  const inputLink = `${base(p.code)}/n2-prep`;
  const run = (fn, ok) => {
    setBusy(true);
    setMsg("");
    fn().then(() => { if (ok) setMsg(ok); loadCust(); loadMinutes(); notifyTodos(); }).catch((e) => setMsg(e.message)).finally(() => setBusy(false));
  };
  const pick = (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (f) run(() => api.importMinutes(code, f), "纪要已提交，后台对题抽答案；纪要正文不留存");
  };
  const result = (q) => {
    const hit = (list) => (list || []).find((x) => x.question === q.id);
    const f = hit(r?.filled);
    if (f) return <span className="chip c-g" title={f.answer}>已答 · {f.answer}</span>;
    const w = hit(r?.confirm);
    if (w) return <span className="chip c-a" title={w.reason}>待确认</span>;
    return hit(r?.defaulted) ? <span className="chip c-n">未答到 · 按默认写法</span> : <span className="sub">未答</span>;
  };
  const items = cust || [];
  const waiting = items.filter((i) => WAITING.includes(i.status));
  const live = items.filter((i) => !WAITING.includes(i.status));
  const confirm = r?.confirm || [];
  const chg = orders ?? (r?.change_orders || []).map((o, k) => ({ ...o, code: `CHG-${String(k + 1).padStart(2, "0")}`, status_name: "草稿 · 待项目经理确认" }));
  const decisions = decs ? decs.map((x) => ({ key: x.ref, ask: x.title, answer: x.result, how: x.by_manager ? "项目经理" : x.deliverable || "签署" }))
    : [...(r?.filled || []).map((x) => ({ ...x, key: x.question, how: x.source || "会议纪要" })),
      ...(r?.defaulted || []).map((x) => ({ ...x, key: x.question, how: "未答到 · 按默认写法" }))];
  const openRevs = (revs?.items || []).filter((x) => x.open);
  const own = { ...(orders ? { orders } : {}), ...(revs ? { revs } : {}) };
  const decide = (o, d) => run(() => api.decideChangeOrder(code, o.id, d));
  const noQ = !questions?.length;
  return (
    <>
      {head(p, "需求")}
      {bad.cust && <LoadFail what="定制项" onRetry={loadCust} />}
      {(bad.orders || bad.revs || bad.decs) && <LoadFail what="变更单、修订指令与决定记录" onRetry={loadCust} />}
      {bad.minutes && <LoadFail what="会议纪要回填" onRetry={loadMinutes} />}
      {bad.intake && <LoadFail what="合同与立项资料" onRetry={loadIntake} />}
      <CockpitDesk code={p.code} seg="requirements" counts={custCounts(cust, stale, orders, revs)} own={own}
        records={{ title: "决定记录", n: decisions.length, body: (
          <>
            {decisions.map((x) => (
              <div key={x.key} className="rq-item"><span>{x.ask} → {x.answer}</span><span className="sub">{x.how}</span></div>
            ))}
            {!decisions.length && <div className="sub">澄清答案回填、签署和项目经理处理的结果记在这里。</div>}
          </>
        ) }}>
      <nav className="in-flow pnl" aria-label="需求分层">
        {[s1, s2, s3].map((x, i) => (
          <Fragment key={x.key}>
            {i > 0 && <span className="in-flow-arrow" aria-hidden="true">→</span>}
            <a className={`in-flow-step in-${x.st}`} href={`#stage-${x.key}`}>
              <span className="in-stage-num mono">{x.st === "done" ? "✓" : x.n}</span>
              <span><b>{x.name}</b><span className="sub">{x.tip}</span></span>
            </a>
          </Fragment>
        ))}
      </nav>
      {msg && <div className="sub" role="status">{msg}</div>}

      <Stage s={s1} aside={<div className="sub">来自 <Src to={inputLink}>输入 · 合同要点卡</Src>：标为“待与客户澄清”或规则检查发现缺口的要点出澄清题</div>}>
        <section className="pnl pad" aria-label="澄清题">
          {!fields ? <div className="sub">合同要点卡核对完成后，这里列出要和客户澄清的题。<Link to={inputLink}>去输入</Link></div> : (
            <>
              <div className="tbl-wrap">
              <table className="tbl">
                <thead><tr><th style={{ width: "34%" }}>澄清题</th><th>推荐选项</th><th>影响</th><th>结果</th></tr></thead>
                <tbody>
                  {(questions || []).map((q) => {
                    const rec = q.options.find((o) => o.recommended) || q.options[0];
                    return (
                      <tr key={q.id}>
                        <td><span className="mono sub">Q{q.no}</span> {q.ask}</td>
                        <td>{rec?.text} {rec?.recommended && <span className="chip c-c">推荐</span>}</td>
                        <td className="sub">{q.affects.join("、") || q.gate}</td>
                        <td>{result(q)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              </div>
              {questions && !questions.length && <div className="sub">规则检查通过，合同要点没有要澄清的。</div>}
              <div className="sb">
                <div className="row">
                  <button className="btn sm" disabled={busy || noQ} onClick={() => run(() => api.clarifyDocx(code))}>下载澄清清单（Word）</button>
                  <label className="btn sm" aria-disabled={busy || noQ}>导入会议纪要
                    <input type="file" hidden accept=".docx,.md,.txt" aria-label="会议纪要文件" disabled={busy || noQ} onChange={pick} /></label>
                </div>
                <span className="sub">{minutes?.status === "failed" ? <span className="err">{minutes.error}</span>
                  : minutes?.status && minutes.status !== "done" ? "纪要回填中…"
                    : r ? `已回填 ${r.filled.length} 题，待确认 ${r.confirm.length}，未答 ${r.pending.length}` : "会上用澄清清单当议程，会后导入纪要自动对题回填"}</span>
              </div>
            </>
          )}
        </section>
      </Stage>

      <Stage s={s2}>
        <section className="pnl pad" aria-label="确认与归类">
          {waiting.length + confirm.length > 0 && <div className="note-amber">待你确认 {waiting.length + confirm.length} 条：确认后才生效</div>}
          <div className="rq-cols">
            <section aria-label="待你确认">
              <h3 className="rq-h">待你确认 <span className="chip c-a">{waiting.length + confirm.length}</span></h3>
              {waiting.map((i) => (
                <div key={i.id} className="rq-item rq-ask">
                  <span><span className="mono sub">{i.code}</span> {i.text}</span>
                  <span className="sub">{i.status_name} · 来自 {i.source_name}{i.deliverable ? ` · ${delivName(i.deliverable)}` : ""}</span>
                  {i.card_id && <div className="row">
                    <button className="btnp" disabled={busy} onClick={() => run(() => api.resolve(i.card_id, { choice: "A" }))}>确认</button>
                    <button className="btn sm" disabled={busy} onClick={() => run(() => api.resolve(i.card_id, { choice: "B" }))}>不采纳</button>
                  </div>}
                </div>
              ))}
              {confirm.map((x) => (
                <div key={x.question} className="rq-item rq-ask">
                  <span>{x.ask} → {x.answer || "（纪要未给明确答案）"}</span>
                  <span className="sub">{x.reason} · 来自 <Src to="#stage-clarify">澄清</Src></span>
                  <div className="row"><Link className="btn sm" to={inputLink}>在要点卡里改</Link></div>
                </div>
              ))}
              {!waiting.length && !confirm.length && <div className="sub">没有待确认的</div>}
            </section>
            <section aria-label="定制项">
              <h3 className="rq-h">定制项 <span className="chip c-g">{live.filter((i) => i.status === "active").length}</span></h3>
              {(more ? live : live.slice(0, 4)).map((i) => (
                <div key={i.id} className="rq-item">
                  <span><span className="mono sub">{i.code}</span> {i.text}</span>
                  {i.reason && <span className="sub">{i.reason}</span>}
                  <span className="sub">{i.deliverable ? `${delivName(i.deliverable)}${i.section ? ` 第 ${i.section} 章` : ""}` : "全部"} · 来自 {i.source_name}{" "}
                    <span className={`chip ${CUST_CLS[i.status] || "c-n"}`}>{i.superseded ? "已被覆盖" : i.status_name}</span></span>
                </div>
              ))}
              {live.length > 4 && <button className="btn sm" onClick={() => setMore(!more)}>{more ? "收起" : `还有 ${live.length - 4} 条 · 展开`}</button>}
              {cust && !live.length && <div className="sub">还没有定制项。客户要求可在启动包客户要求栏、顾问对话或改稿时提出。</div>}
            </section>
            <section aria-label="变更单">
              <h3 className="rq-h">变更单 <span className="chip c-n">{chg.length}</span></h3>
              {chg.map((o, k) => (
                <div key={o.id ?? k} className="rq-item"><span><span className="mono sub">{o.code}</span> {o.request}</span>
                  <span className="sub">影响 {(o.affects || []).join("、") || "待定"}{o.schedule ? ` · ${o.schedule}` : ""} · <span className={`chip ${o.status === "effective" ? "c-g" : o.status === "rejected" ? "c-n" : "c-a"}`}>{o.status_name}</span></span>
                  {o.id != null && (o.status === "draft" || o.status === "agreement") && (can(o, o.status === "draft" ? "confirm" : "agreement_signed")
                    ? <div className="row">
                      {o.status === "draft" && <button className="btnp" disabled={busy} onClick={() => decide(o, "confirm")}>确认</button>}
                      {o.status === "draft" && <button className="btn sm" disabled={busy} onClick={() => decide(o, "reject")}>驳回</button>}
                      {o.status === "agreement" && <button className="btn sm" disabled={busy} onClick={() => decide(o, "agreement_signed")}>补充协议已签</button>}
                    </div>
                    : <span className="sub" role="note">待项目经理确认 · {blockedReason(o, o.status === "draft" ? "confirm" : "agreement_signed")}</span>)}
                </div>
              ))}
              {!chg.length && <div className="sub">超出合同范围的需求会起草变更单，由项目经理确认。</div>}
            </section>
          </div>
        </section>
      </Stage>

      <Stage s={s3} last>
        <section className="pnl pad" aria-label="范围确认"><div className="sb">
          <span>{d1 ? `${d1.title} · ${DELIV_STATUS[d1.status]?.label || d1.status}；生效定制项 ${items.filter((i) => i.status === "active").length} 条、决定 ${decisions.length} 条` : "本项目没有启动包"}</span>
          {d1 && <Link className="btn sm" to={`${base(p.code)}/deliverables/D1`}>去启动包</Link>}
        </div></section>
      </Stage>

      <section className="pnl pad rq-side" aria-label="修订指令">
        <div className="cap">贯穿全程 · 不分先后</div>
        <h2 className="h2 in-stage-ttl">修订指令（一次性） <span className="chip c-a">{openRevs.length}</span></h2>
        {openRevs.map((x) => (
          <div key={x.ref} className="rq-item">
            <span>{x.deliverable && <span className="mono sub">{delivName(x.deliverable)}{x.section ? ` 第 ${x.section} 章` : ""}</span>} {x.text}</span>
            <span className="sub">{x.route_name}{x.deliverable && <> · <Link to={`${base(p.code)}/deliverables/${x.deliverable}`}>去改</Link></>}</span>
          </div>
        ))}
        {!openRevs.length && <div className="sub">签署人退回、客户意见、上游变更、顾问对话四条回路的修订指令汇到这里。</div>}
      </section>
      </CockpitDesk>
    </>
  );
}

const FORMAT = { docx: "Word", pptx: "PPT", xlsx: "Excel", platform: "平台内" };

// 四期 A33：输出页按阶段列 D1～D8 输出包（组件清单来自产品配置），已签署的给只读查看；每个阶段一键导出阶段包（未签署带“草稿”水印）。
function Components({ items }) {
  return (
    <div className="row" style={{ flexWrap: "wrap", gap: 4, marginTop: 4 }}>
      {items.map((x) => (
        <span key={x.id} className="chip" title={`${x.id}${x.client_signs ? " · 客户签字" : ""}${x.default ? "" : " · 可选"}`}>
          {x.name} · {FORMAT[x.format] || x.format}{x.default ? "" : "（可选）"}
        </span>
      ))}
    </div>
  );
}

export function OutputPage({ code }) {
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
      {head(p, "输出")}
      {bad.out && <LoadFail what="按阶段的交付清单" onRetry={loadOut} />}
      {bad.gates && <LoadFail what="待签署的关口" onRetry={loadGates} />}
      <CockpitDesk code={p.code} seg="output" counts={outputCounts(p)} gates={gates}
        onSigned={() => { loadGates(); load(); loadOut(); notifyTodos(); }}
        records={{ title: "签署记录", n: signed.length, body: (
          <ul className="lst">
            {signed.map((d) => <li key={d.code} className="sb"><span><span className="mono sub">{d.code}</span> {d.title}</span><span className="chip c-g">已冻结</span></li>)}
            {signed.length === 0 && <li><EmptyState title="还没有已签署的交付件">交付件过了质量门禁后，在上方签署。</EmptyState></li>}
          </ul>
        ) }}>
      <div className="grid-main">
        <section className="pnl pad" aria-label="交付件">
          <h2 className="h2">输出包</h2>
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

// 交付管理（示意 54 v4）：一页四页签——交付件 / 计划与人日 / 变更 / 异常处理；各页签沿用原页面，套同一页签条
export function DmTabs({ code, children }) {
  const { pathname } = useLocation();
  const seg = pathname.split("/")[3] || "";
  return (
    <>
      <nav className="tabs" aria-label="交付管理">
        {DM_TABS.map(([s, label]) => (
          <Link key={s} to={`${base(code)}/${s}`} className={s === seg ? "on" : undefined} aria-current={s === seg ? "page" : undefined}>{label}</Link>
        ))}
      </nav>
      {children}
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
      <ol className="row sm" aria-label="收尾顺序" style={{ listStyle: "none", padding: 0, gap: 6 }}>
        {CLOSE_STEPS.map(([k, label], i) => <li key={k} className="chip">{i > 0 && "→ "}{label}</li>)}
      </ol>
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

export function SettingsPage({ code }) {
  const { p, error, load } = useProject(code);
  const [params] = useSearchParams();
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  return (
    <>
      {head(p, can(p, "manage") ? "交付设置" : "成员与结项")}
      {params.get("new") === "1" && (
        <div className="pnl pad" role="status" aria-label="立项后下一步">
          立项完成。下一步：在下面勾选项目成员并添加（立项后团队只在“交付设置 › 团队与转交”维护），然后<Link to={base(p.code)}>回驾驶舱</Link>开始启动包。
        </div>
      )}
      <Members code={p.code} />
      <KeyPersons code={p.code} />
      <FieldMatrix code={p.code} />
      <ClientTemplate code={p.code} />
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

// 六期 A122：项目管理横线（六期 A127 起为左栏“项目管理 › 计划”）
export function PmPage({ code }) {
  const { p, error, load } = useProject(code);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  return <>{head(p, "计划")}<PmLine code={p.code} /></>;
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
