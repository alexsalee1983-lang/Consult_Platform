// 项目内各页（四期 A37，docs/交付链输入输出方案.md 8.1）：项目栏（左）+ 页面（右）。项目栏放全景、“输入 → 需求 → 分析 → 输出”
// 竖向交付链、D1～D8、调研助手、设置，取代 A25② 的横向五导航；各页复用已有面板组件。
// 条目上的“⌖ 全景”回全景并带 focus（节点 id 与 GET .../panorama 一致）。调研助手全屏单开（现场用），交付件页挂在“输出”下。
import { Fragment, useCallback, useEffect, useState } from "react";
import { Link, Outlet, useLocation, useParams, useSearchParams } from "react-router";
import { api, DELIV_STATUS } from "../api.js";
import { useAuth } from "../auth.jsx";
import Assessment from "../components/Assessment.jsx";
import { Loading, TopBar } from "../components/common.jsx";
import { groupCards } from "../components/CardEvidence.jsx";
import Closeout from "../components/Closeout.jsx";
import ConfirmCard from "../components/ConfirmCard.jsx";
import Evidence from "../components/Evidence.jsx";
import Intake from "../components/Intake.jsx";
import ProjectProfile from "../components/ProjectProfile.jsx";
import Members from "../components/Members.jsx";
import Retention from "../components/Retention.jsx";
import RunPanel from "../components/RunPanel.jsx";
import SelfEval from "../components/SelfEval.jsx";
import StrictCards from "../components/StrictCards.jsx";
import Survey from "../components/Survey.jsx";
import { useAgentView } from "../components/AgentActivity.jsx";
import { canPersist } from "../survey/draft.js";

const base = (code) => `/project/${encodeURIComponent(code)}`;

export function LocateLink({ code, node }) {
  return <Link className="locate" to={`${base(code)}?focus=${encodeURIComponent(node)}`} title="回全景并高亮这个节点">⌖ 全景</Link>;
}

// 页面（项目栏在左栏里，五期 A51）；交付件页（/deliverables/Dx）面包屑显示 项目 / 输出 / Dx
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
    }).catch(() => {});
    return () => { live = false; };
  }, [code, user?.username]);
  const onSettings = pathname.endsWith("/settings");
  return (
    <div className="content">
      {alone && !onSettings && (
        <div className="note-amber" role="status" aria-label="待配项目成员">
          这个项目还没有其他成员，<Link to={`${base(code)}/settings?new=1`}>先去设置里勾选项目成员</Link>，再开始启动包。
        </div>
      )}
      {dcode && <div className="sub">{code} / <Link to={`${base(code)}/output`}>输出</Link> / {decodeURIComponent(dcode)}</div>}
      <Outlet />
    </div>
  );
}

function useProject(code) {
  const [p, setP] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => { api.project(code).then(setP).catch(setError); }, [code]);
  useEffect(load, [load]);
  return { p, error, load };
}

const head = (p, title) => <TopBar cap={`${p.code} · ${p.industry} · 阶段 ${p.phase_name}`} title={`${title} · ${p.service}`} />;

// 输入页分层（A71，负责人 12-02）：合同 → [D2 调研包已发布] → 场前回收 → 现场访谈，有先后。
// D2 调研包是输出（交付件），这里只当关口显示：未发布时场前自评、现场填答都不能开始（A59）。
// 顶部流程条看进度，下面按层竖排；合同核对完、授权签齐后第 1 层收起成摘要。只算状态，不改各层接口。
export function inputStages({ intake, evs, packs, d2, selfevals, strict }) {
  const card = intake?.card;
  const miss = intake?.gate1?.missing || [];
  let c;
  if (intake && !intake.intake) c = { st: "done", tip: "旧流程项目 · 要点在 D1 表单" };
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
    : { st: "todo", tip: pub ? "待现场访谈" : "待 D2 发布" };
  return {
    gate: { key: "d2", name: "D2 调研包", ...g },
    stages: [
      { key: "contract", n: 1, name: "合同", title: "合同要点卡与授权", out: "范围、不包含项、档位 → D1 与立项设置", ...c },
      { key: "prep", n: 2, name: "场前回收", title: strict ? "去标识摘要卡" : "客户资料与自评答卷", out: "资料预填与自评答案 → 答案池，自评收回后生成现场议程", ...v },
      { key: "onsite", n: 3, name: "现场访谈", title: "调研助手与纪要补录", out: "现场答卷与纪要 → 答案池 → D3 事实清单", ...s },
    ],
  };
}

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
  const step = params.get("new") ? 2 : 0;          // 新建项目三步：第 1 步在立项弹窗，第 2、3 步在这里
  const [evs, setEvs] = useState(null);
  const [intake, setIntake] = useState(null);
  const [packs, setPacks] = useState(null);
  const [d2, setD2] = useState(null);
  const [selfevals, setSelfevals] = useState(null);
  const [open, setOpen] = useState(null);         // 第 1 层展开；null = 按状态（已完成收起）
  const loadEvs = useCallback(() => { api.evidences(code).then(setEvs).catch(() => setEvs([])); }, [code]);
  const loadIntake = useCallback(() => { api.intake(code).then(setIntake).catch(() => setIntake(null)); }, [code]);
  useEffect(loadEvs, [loadEvs]);
  useEffect(loadIntake, [loadIntake]);
  useEffect(() => {
    api.surveyPacks(code).then(setPacks).catch(() => setPacks([]));
    api.d2Pack(code).then(setD2).catch((e) => setD2({ error: e.message }));
    api.selfevalPacks(code).then(setSelfevals).catch(() => setSelfevals([]));
  }, [code]);
  if (!p) return <Loading error={error} />;
  const strict = p.tier === "strict";
  const { gate, stages } = inputStages({ intake, evs, packs, d2, selfevals, strict });
  const [c, v, s] = stages;
  const card = intake?.card;
  const folded = c.st === "done" && card;
  const showContract = open ?? (step > 0 || !folded);
  const d2Link = `${base(p.code)}/deliverables/D2`;
  const needD2 = gate.st !== "done" && (
    <div className="note-amber" role="status">先发布 D2 调研包{d2?.error ? `：${d2.error}` : ""}。<Link to={d2Link}>去 D2</Link></div>
  );
  const items = (kinds) => (evs || []).filter((e) => kinds.includes(e.kind));
  const reload = () => { load(); loadEvs(); };
  return (
    <>
      {head(p, "输入")}
      <nav className="in-flow pnl" aria-label="输入分层">
        {stages.map((x, i) => (
          <Fragment key={x.key}>
            {i === 1 && (
              <>
                <span className="in-flow-arrow" aria-hidden="true">→</span>
                <Link className={`in-flow-gate in-${gate.st}`} to={d2Link} title="D2 调研包在交付件 D2 生成，项目经理签署后发布">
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

      <Stage s={c} aside={folded && (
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
      )}>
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
    </>
  );
}

export function AnalysisPage({ code }) {
  const { p, error, load } = useProject(code);
  // 四期 A32②：证据原文并排与同源合卡（只管展示，处理仍逐张）
  const [ev, setEv] = useState({ groups: [], evidence: {} });
  const loadEv = useCallback(() => { api.cardEvidence(code).then(setEv).catch(() => setEv({ groups: [], evidence: {} })); }, [code]);
  useEffect(loadEv, [loadEv]);
  // 五期 A65：卡片走统一接口（类型、卡门禁、推翻须写理由）；事实确认在 D3 页处理，这里只给一行入口
  const [unified, setUnified] = useState(null);
  const loadCards = useCallback(() => { api.cards(code).then(setUnified).catch(() => setUnified(null)); }, [code]);
  useEffect(loadCards, [loadCards]);
  const done = async () => { await load(); loadEv(); loadCards(); };
  if (!p) return <Loading error={error} />;
  const list = unified ? unified.filter((c) => c.source === "confirmation") : p.confirmations;
  const facts = unified ? unified.filter((c) => c.source === "fact") : [];
  const waitClient = facts.filter((f) => f.owner === "client").length;
  const card = (c) => (
    <Fragment key={c.id}>
      <li style={{ textAlign: "right" }}><LocateLink code={p.code} node={`card:${c.id}`} /></li>
      <ConfirmCard c={c} evidence={ev.evidence[String(c.id)]} onDone={done} />
    </Fragment>
  );
  return (
    <>
      {head(p, "分析")}
      <section className="pnl pad" aria-label="待你确认">
        <div className="sb"><h2 className="h2">待你确认 · 检查点</h2><span className="mono" style={{ color: "var(--amber)" }}>{list.length + facts.length}</span></div>
        <ul className="lst">
          {facts.length > 0 && (
            <li className="card" aria-label="事实确认">
              <div className="sb"><span><span className="chip c-n">事实确认</span> {facts.length} 条事实待定{waitClient ? `（其中 ${waitClient} 条等客户补证）` : ""}</span>
                <Link className="btn" to={`${base(p.code)}/deliverables/D3`}>去 D3 确认</Link></div>
            </li>
          )}
          {groupCards(list, ev.groups).map((g) => (g.cards.length > 1 ? (
            <li key={`g-${g.cards[0].id}`} className="card card-group pnl pad" aria-label={`同源确认卡：${g.source}`}>
              <div className="sb"><span>同一份资料 <span className="mono" style={{ color: "var(--cyan)" }}>{g.source}</span> {g.title}</span>
                <span className="sub">{g.cards.length} 张，逐张处理</span></div>
              <ul className="lst">{g.cards.map(card)}</ul>
            </li>
          ) : card(g.cards[0])))}
          {list.length + facts.length === 0 && <li className="sub">没有待确认事项</li>}
        </ul>
      </section>
      <Assessment code={p.code} />
    </>
  );
}

// 需求页（A37 新增）：客户和项目组“要什么、定了什么”。每条标来源与生效状态；所有入口进来的要求先回显确认再生效。
// 定制项沿用 A30 接口；修订指令、决定记录、变更单随 A33～A36 接口接入，先占位。
const CUST_CLS = { active: "c-g", pending_pm: "c-a", proposed: "c-a", unacceptable: "c-r" };
const REQ_TABS = [["cust", "定制项"], ["rev", "修订指令"], ["dec", "决定记录"], ["chg", "变更单"]];

export function RequirementsPage({ code }) {
  const { p, error } = useProject(code);
  const [cust, setCust] = useState(null);
  const [tab, setTab] = useState("cust");
  useEffect(() => { api.customizations(code).then((d) => setCust(d.items)).catch(() => setCust([])); }, [code]);
  if (!p) return <Loading error={error} />;
  const n = { cust: cust ? cust.length : "—", rev: 0, dec: 0, chg: 0 };
  return (
    <>
      {head(p, "需求")}
      <div className="sub">客户和项目组“要什么、定了什么”都在这里；每条标来源和生效状态，所有入口进来的要求先回显确认再生效。</div>
      <nav className="tabs" aria-label="需求分类">
        {REQ_TABS.map(([k, t]) => (
          <button key={k} type="button" className={tab === k ? "on" : undefined} aria-pressed={tab === k} onClick={() => setTab(k)}>
            {t} <span className="mono">{n[k]}</span>
          </button>
        ))}
      </nav>
      {tab === "cust" ? (
        <section className="pnl pad" aria-label="定制项">
          <table className="tbl">
            <thead><tr><th>定制项</th><th>入口</th><th>类型</th><th>状态</th><th>交付件</th></tr></thead>
            <tbody>
              {(cust || []).map((i) => (
                <tr key={i.id}>
                  <td><span className="mono sub">{i.code}</span> {i.text}{i.reason && <div className="sub">{i.reason}</div>}</td>
                  <td>{i.source_name}</td>
                  <td>{i.kind_name}</td>
                  <td><span className={`chip ${CUST_CLS[i.status] || "c-n"}`}>{i.superseded ? "已被覆盖" : i.status_name}</span></td>
                  <td>{i.deliverable ? `${i.deliverable}${i.section ? ` 第 ${i.section} 章` : ""}` : "全部"}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {cust && cust.length === 0 && <div className="sub">还没有定制项。客户要求可在 D1 客户要求栏、顾问对话或改稿时提出。</div>}
        </section>
      ) : (
        <section className="pnl pad" aria-label={REQ_TABS.find(([k]) => k === tab)[1]}>
          <div className="sub">暂无。{{ rev: "签署人退回、客户意见、上游变更、顾问对话四条回路的修订指令将汇到这里。",
            dec: "合同要点卡、签署与项目经理确认的决定将记在这里。",
            chg: "超出合同范围的需求将生成变更单，由项目经理确认。" }[tab]}</div>
        </section>
      )}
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
  useEffect(() => { api.outputs(code).then(setOut).catch(() => setOut({ stages: [], closeout: [] })); }, [code]);
  const { on: agentView } = useAgentView();   // 交付链运行面板属 Agent 运行情况，默认隐藏；非项目经理只读（四期 A29）
  const [canManage, setCanManage] = useState(false);
  useEffect(() => {
    if (agentView) api.panorama(code, true).then((d) => setCanManage(Boolean(d.can_manage_runs))).catch(() => {});
  }, [code, agentView]);
  if (!p) return <Loading error={error} />;
  const status = Object.fromEntries(p.deliverables.map((d) => [d.code, d.status]));
  const stages = out?.stages?.length ? out.stages
    : [{ stage: "", deliverables: p.deliverables.map((d) => ({ ...d, components: [], signed: d.status === "signed" })) }];
  const exportStage = (stage) => {
    setMsg("");
    api.exportStage(p.code, stage).then((r) => setMsg(`已导出 ${r.name}`)).catch((e) => setMsg(e.message || "导出失败"));
  };
  return (
    <>
      {head(p, "输出")}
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
                          <span className="mono sub" style={{ marginRight: 8 }}>{d.code}</span>{d.title}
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
        {agentView && <RunPanel code={p.code} strict={p.tier === "strict"} onChange={load} canManage={canManage} />}
      </div>
    </>
  );
}

export function SettingsPage({ code }) {
  const { p, error, load } = useProject(code);
  const [params] = useSearchParams();
  if (!p) return <Loading error={error} />;
  return (
    <>
      {head(p, "设置")}
      {params.get("new") === "1" && (
        <div className="pnl pad" role="status" aria-label="立项后下一步">
          立项完成。下一步：在下面勾选项目成员并添加，然后<Link to={base(p.code)}>回驾驶舱</Link>开始启动包。
        </div>
      )}
      <Members code={p.code} />
      <Retention p={p} onChange={load} />
      <Closeout p={p} onChange={load} />
    </>
  );
}

// 调研助手全屏：不带侧栏和项目导航，现场用
export function SurveyFull({ code }) {
  const { p, error } = useProject(code);
  if (!p) return <div className="full"><Loading error={error} /></div>;
  return (
    <div className="full">
      <div className="sb"><Link className="sub" to={`${base(p.code)}/input`}>← 返回 {p.code} · 输入</Link><span className="cap">{p.service}</span></div>
      <Survey code={p.code} tier={p.tier} />
    </div>
  );
}
