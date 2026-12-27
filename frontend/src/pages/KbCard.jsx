import { useCallback, useEffect, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { api } from "../api.js";
import { hasRole, RequirePage, ROLE_NAMES, useAuth } from "../auth.jsx";
import { Loading } from "../components/common.jsx";
import Drawer from "../components/Drawer.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import { ArbitrateView, BatchView, LowView, OverdueView, SettingView, SourceView, StuckView } from "../components/KbCardViews.jsx";
import ExpertBench from "./ExpertBench.jsx";
import KbReview from "./KbReview.jsx";
import KbSignoff from "./KbSignoff.jsx";
import { useDoneBack } from "../components/FromBack.jsx";
import DiffView from "../components/KbDiffView.jsx";

// 六期 A156（总成 2.3“从任务卡进来就是这张卡的处理页”；走查 EX1、EX2、EX3、LD1）：知识侧单卡处理页。
// 我的任务里的新增槽位提议、槽位删减 / 降级、规则校准、黄金样例认可、本体变更、试写校准规则变更待审卡直达这里，
// 办完回我的任务并提示“已收 1 张”；健康总览只留计数，不再承担处理。只显示编号、计数与状态，不含检索原文和交付件正文。
// 试写校准规则变更只给业务负责人批（审批抽屉：批准 / 驳回 + 理由）；本体变更核对只给知识管理员且作者不能自审（#1264）；其余只给知识专家，别人只读。
export const DONE_NOTICE = "已收 1 张";
const slotText = (s) => (s ? `need ${s.need}${s.required ? " · 必需" : ""}` : "已删除");
const sameRef = (ref) => (c) => String(c.ref_id) === ref;
// 总成 6.0 第 5 条：本体变更提议用差异视图——左 = 控制项现行检查点，右 = 认可后（多出新检查点，目标随输入框更新）
const ontologyDiff = (c, objective) => [
  ...(c.checkpoints || []).map((p) => ` ${p.code} ${p.objective}`),
  `+${c.next_checkpoint} ${objective?.trim() || "（检查点目标待填）"}`,
];

// title 页标题；load 取数据并挑出这张卡涉及的条目；who 能处理的角色；
// text 需要写的一句话（required 为必填）；yes/no 两个按钮；body 条目明细
// View：整张卡自带处理视图（#1234 K2：超期汇总、来源确认、批次合并卡内处理，不再进旧审批队列）
// Page：整页就是这张卡（#1234 K2 ④：单版本审阅、专家认可、槽位认可从 /kb/review、/kb/bench、/kb/signoff 搬来），只给知识角色
export const CARD_KINDS = {
  version: { title: "知识审批", Page: KbReview },
  practice: { title: "认可 / 改稿", Page: ExpertBench },
  signoff: { title: "槽位认可", Page: KbSignoff },
  overdue: { title: "知识待办超时督办", who: "project_lead", View: OverdueView },
  source: { title: "来源确认", who: "knowledge_admin", View: SourceView },
  batch: { title: "批次审核", who: "knowledge_expert", View: BatchView },
  // #1234 K2 ②：卡住任务（交付链延迟，项目经理；权限后端按项目判）、修改设置（网关排队，系统管理员）
  stuck: { title: "卡住任务", View: StuckView },
  setting: { title: "修改设置", who: "sys_admin", View: SettingView },
  // #1234 K2 ②：确认低置信标签（待挂载池汇总卡，知识管理员；知识专家后端只给本专业）
  low: { title: "确认低置信标签", View: LowView },
  // 总成 6.0 第 5 条：裁决视图（两家模型结论冲突，两方意见并排选一个 + 理由），知识专家
  arbitrate: { title: "裁决", who: "knowledge_expert", View: ArbitrateView },
  proposal: {
    title: "新增槽位提议", who: "knowledge_expert", yes: "采纳", no: "不采纳",
    load: (ref, product) => api.kbDiscovery().then((d) => (d.proposals || []).filter((p) => p.product === product)),
    decide: (c, decision) => api.kbDecideProposal(c.ref_id, decision),
    body: (c) => <span className="sub">{(c.stages || []).join("、")} · 同类检索零命中 {c.hits} 次</span>,
  },
  change: {
    title: "槽位删减 / 降级认可", who: "knowledge_expert", yes: "认可",
    text: { label: "认可理由", required: true },
    load: (ref) => api.kbDiscovery().then((d) => (d.changes || []).filter(sameRef(ref))
      .map((c) => ({ ...c, title: `槽位${c.label}：${c.key}` }))),
    decide: (c, _decision, reason) => api.kbApproveSlotChange(c.ref_id, reason),
    body: (c) => <span className="sub">{slotText(c.old)} → {slotText(c.new)}（认可前仍按原槽位计）</span>,
  },
  calibration: {
    title: "规则校准", who: "knowledge_expert", yes: "采纳", no: "不采纳",
    load: (ref) => api.kbCalibration().then((d) => (d.cards || []).filter(sameRef(ref))),
    decide: (c, decision) => api.kbDecideCalibration(c.ref_id, decision),
    body: (c) => <span className="sub">签字前改动与可写判断不符 {c.diverged}/{c.n} 份</span>,
  },
  golden: {
    title: "黄金样例认可", who: "knowledge_expert", yes: "认可", no: "不认可",
    load: (ref) => api.kbGolden().then((d) => (d.cards || []).filter(sameRef(ref))),
    decide: (c, decision) => api.kbDecideGolden(c.ref_id, decision),
    body: (c) => <span className="sub"><span className="mono">{c.slot}</span> · 分数 {c.score} · {c.why}（每章保留 1～3 份）</span>,
  },
  pool: {
    title: "本体变更认可", who: "knowledge_expert", yes: "认可", no: "不采纳",
    text: { label: "检查点目标（选填）" },
    load: (ref) => api.kbLinkPool().then((d) => (d.cards || []).filter(sameRef(ref))),
    decide: (c, decision, objective) => api.kbDecideOntologyChange(c.ref_id, decision, objective),
    body: (c, objective) => (
      <div className="col g6">
        <span className="sub">{c.product} · {c.control} {c.control_name} · 待挂载 {c.size} 条{c.reason ? ` · ${c.reason}` : ""}</span>
        {c.next_checkpoint && <DiffView lines={ontologyDiff(c, objective)} oldLabel="现行检查点" newLabel="认可后" />}
      </div>
    ),
  },
  // 六期 C8（#2157，总成 6.0 第 3 条）：产品基线差异审阅——基线候选生成，给产品专家；左现行基线、右候选；进后补清单，不阻塞发布
  baseline: {
    title: "产品基线差异审阅", who: "knowledge_expert", yes: "认可", no: "退回",
    text: { label: "理由（退回必填）" },
    load: (ref) => api.kbBaselineReview().then((d) => (d.cards || []).filter(sameRef(ref))),
    decide: (c, decision, reason) => api.kbDecideBaselineReview(c.ref_id, decision === "accept" ? "accept" : "return", reason),
    body: (c) => (
      <div className="col g6">
        <span className="sub">{c.trigger}{(c.basis || []).length ? ` · 依据 ${c.basis.join("、")}` : ""} · 后补清单，不阻塞发布；批不批由业务负责人定</span>
        <DiffView lines={c.diff || []} oldLabel="现行基线" newLabel="候选" />
      </div>
    ),
  },
  // #1586 总成 6.10、A12：版式认可（公司模板版式变更或签级模板，知识管理员审过后），差异视图左生效版右本版、逐部位标差异
  layout: {
    title: "版式认可", who: "knowledge_expert", yes: "认可版式",
    load: (ref) => Promise.all([api.companyTemplates(), api.companyTemplateCompare(ref)]).then(([list, cmp]) => {
      const v = (list.versions || []).find((x) => String(x.id) === ref);
      if (!v || v.status !== "pending" || v.stage !== "reviewed" || !v.needs_expert || v.expert_by) return [];
      return [{ ...cmp, ref_id: v.id, title: `公司模板 ${v.kind_name} ${v.label} 版式变更待认可` }];
    }),
    decide: (c) => api.expertAckCompanyTemplate(c.ref_id),
    body: (c) => <LayoutDiff c={c} />,
  },
  // #1234 K2 ②：决定采购（54-v4 K_MD.buy）：付费标准采集机拿不到原件，负责人定买不买
  buy: {
    title: "决定采购", who: "project_lead", yes: "同意采购", no: "暂不采购",
    load: (ref) => api.kbPurchase().then((d) => (d.cards || []).filter(sameRef(ref))),
    decide: (c, decision) => api.kbDecidePurchase(c.ref_id, decision === "accept" ? "buy" : "skip"),
    body: (c) => (
      <div className="col g6">
        <span className="sub">付费标准，采集机已试 {c.attempts} 次拿不到原件{c.demand ? ` · ${c.demand} 个项目要用` : ""}{c.need_by ? ` · ${c.need_by} 前要用` : ""}</span>
        <span className="sub">{c.impact}</span>
      </div>
    ),
  },
  "pool-check": {
    // #1264：专家认可的新检查点由作者以外的知识管理员核对编号与措辞；通过只记审计，退回把检查点标 returned
    title: "本体变更核对", who: "knowledge_admin", yes: "核对通过", no: "退回", self: true,
    load: (ref) => api.kbLinkPool().then((d) => (d.checks || []).filter((c) => !ref || c.checkpoint === ref)
      .map((c) => ({ ...c, ref_id: c.checkpoint, title: `本体变更待核对：${c.checkpoint}` }))),
    decide: (c, decision) => api.kbCheckOntologyChange(c.checkpoint, decision === "accept"),
    body: (c) => (
      <span className="sub"><span className="mono">{c.checkpoint}</span> · {c.product} · {c.control}
        · 目标措辞“{c.objective || "（未写）"}” · 作者 {c.author}</span>
    ),
  },
  trial: {
    title: "试写校准规则变更审批", who: "project_lead", yes: "批准", no: "驳回", drawer: true,
    text: { label: "理由", required: true },
    load: (ref) => api.kbTrialCalibration().then((d) => (d.cards || []).filter(sameRef(ref))),
    decide: (c, decision, reason) => api.kbDecideTrial(c.ref_id, decision, reason),
    body: (c) => (
      <ul className="lst" aria-label="建议调整">
        {(c.suggestions || []).map((s) => (
          <li key={s.key}><span className="mono">{s.key}</span>
            <span className="sub"> {(s.current || []).join("、")} → {(s.proposed || []).join("、")}</span>
            <div className="sub">{s.reason}</div></li>
        ))}
      </ul>
    ),
  },
};

function LayoutDiff({ c }) {
  const rows = (c.rows || []).filter((r) => r.changed);
  const locked = (c.rows || []).some((r) => r.locked && !r.changed);
  return (
    <div className="col g8">
      <span className="sub">认可后交业务负责人批，批准前旧版继续用{locked ? " · 程序锁定区（资质边界页脚、密级、修订说明位）锁定区未改" : ""}</span>
      {rows.map((r) => (
        <div key={r.part} className="col g6">
          <span className="cap">{r.part}{r.layout ? " · 版式" : ""}</span>
          <DiffView lines={(r.diff || []).map((d) => `${d.op === "-" ? "-" : "+"}${d.text}`)}
            oldLabel={`生效版 ${c.base}`} newLabel={`本版 ${c.version}`} />
        </div>
      ))}
    </div>
  );
}

const WHO = ROLE_NAMES;   // A194：角色名唯一定义在 auth.jsx

function Decide({ spec, card, can, mine, onDone, text, setText }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const short = spec.text?.required && text.trim().length < 2;
  async function run(decision) {
    setBusy(true);
    setErr("");
    try {
      await spec.decide(card, decision, text.trim());
      onDone(card);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  }
  if (!can) return <span className="sub">只读：这张卡由{WHO[spec.who]}处理。</span>;
  if (mine) return <span className="sub">作者不能自审，请由另一位知识管理员核对。</span>;
  return (
    <div className="col g6">
      {spec.text && (
        <textarea className="inp" rows={2} maxLength={500} aria-label={spec.text.label} value={text}
          placeholder={`${spec.text.label}${spec.text.required ? "（必填，勿写客户原文）" : "（勿写客户原文）"}`}
          onChange={(e) => setText(e.target.value)} />
      )}
      <div className="row g6">
        <button type="button" className="u-btn pri sm" disabled={busy || short} onClick={() => run("accept")}>{spec.yes}</button>
        {spec.no && <button type="button" className="u-btn sm" disabled={busy || short} onClick={() => run("dismiss")}>{spec.no}</button>}
      </div>
      {err && <div className="err" role="alert">{err}</div>}
    </div>
  );
}

function CardItem({ spec, card, can, mine, onDone }) {
  const [text, setText] = useState("");   // 本体变更卡的差异视图右栏随输入更新
  return (
    <section className="pnl pad g8" aria-label={card.title}>
      <h2 className="h2">{card.title}</h2>
      {spec.body(card, text)}
      <Decide spec={spec} card={card} can={can} mine={mine} onDone={onDone} text={text} setText={setText} />
    </section>
  );
}

export default function KbCard() {
  const { kind } = useParams();
  const [params] = useSearchParams();
  const { user } = useAuth();
  const spec = CARD_KINDS[kind];
  const ref = params.get("ref") || "";
  const product = params.get("product") || "";
  const [items, setItems] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => {
    setError(null);
    if (spec?.load) spec.load(ref, product).then(setItems).catch(setError);
  }, [spec, ref, product]);
  useEffect(load, [load]);
  const done = useDoneBack();   // 六期 A186：办完 replace 回来源（默认我的任务），后退不回已办页
  const back = () => done({ notice: DONE_NOTICE });
  const finished = (card) => {
    const rest = items.filter((x) => x.ref_id !== card.ref_id);
    if (rest.length) setItems(rest);          // 一张卡含多条提议时逐条办，全部办完才回
    else back();
  };
  const toTasks = <Link className="u-btn sm" to="/my-tasks">回我的任务</Link>;
  const header = <PageHeader cap={<><Link to="/my-tasks">我的任务</Link> / 审批认可</>} title={spec?.title || "处理任务卡"} />;
  if (!spec) return <>{header}<EmptyState title="没有这类任务卡" action={toTasks} /></>;
  if (spec.Page) return <RequirePage page="kbReview"><spec.Page /></RequirePage>;
  if (spec.View) {
    return (
      <div className="col g12">
        {header}
        <spec.View refId={ref} kind={params.get("kind") || ""} batch={params.get("batch") || ""} project={params.get("project") || ""}
          can={!spec.who || hasRole(user, spec.who)} onAllDone={back} />
        <div className="row">{toTasks}</div>
      </div>
    );
  }
  if (error) {
    return <>{header}<Loading error={error} />
      <div className="row g6"><button type="button" className="u-btn sm" onClick={load}>重试</button>{toTasks}</div></>;
  }
  if (!items) return <>{header}<Loading /></>;
  const can = hasRole(user, spec.who);
  if (!items.length) return <>{header}<EmptyState title="这张卡已处理或已不在待办里" action={toTasks} /></>;
  const list = items.map((c) => <CardItem key={c.ref_id} spec={spec} card={c} can={can}
    mine={Boolean(spec.self && c.author === user?.username)} onDone={finished} />);
  return (
    <div className="col g12">
      {header}
      {spec.drawer ? <Drawer title={spec.title} onClose={() => done()}>{list}</Drawer> : list}
    </div>
  );
}
