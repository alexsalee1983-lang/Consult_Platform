// 六期 #1147 第二批：现场调研（issue 1595 起 回收、验证并入 n2-run 页签），中期汇报 › 报告（总成 5.3、5.13.3）。
// 只复用已有接口与组件，不加接口、不加迁移：
// 回收与汇总（issue 1505）= hero 四环 + 到货曲线 + 投放区｜页签 台账 / 三类汇总 / 追问清单｜回收完成关口；台账（还缺的资料取 GET /onsite/daily 的 missing；严格保护为摘要卡）｜纪要与观察；
// 技术验证抽样 = 按现场观察录入，只记结论与样本编号、不存配置原文，结论进事实清单（深度交付在回收页签列结果表）；
// 报告 = 差距分析报告一个交付件三侧面：工作台（交付件页）｜判定例外（差距判定清单，从 事实 搬来）｜专家审阅（评审意见里专家来源的）。
import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api.js";
import { LoadFail, Loading, ProjectLoading } from "../components/common.jsx";
import AnalysisDesk from "../components/AnalysisDesk.jsx";
import { COLLECT_SUBS, CollectDigest, CollectGate, CollectHero, SubTabs, useCollectSummary } from "../components/CollectSummary.jsx";   // issue 1505 E4 回收与汇总
import Evidence from "../components/Evidence.jsx";
import GapJudgement from "../components/GapJudgement.jsx";
import MaterialImport from "../components/MaterialImport.jsx";   // 六期 #1232 导入栏（收口 #1204 A108）
import { ResearchOverview, SessionsTab } from "../components/OnsiteResearch.jsx";   // 六期 v3.5 5.15（#1587）场次两段、取证矩阵、收工确认
import { EmptyState, RelLink, StatusChip } from "../components/kit.jsx";
import { MissingFacts } from "./FactsPage.jsx";   // 六期 #1186 事实清单标缺证的进回收
import PostInterview from "../components/PostInterview.jsx";
import StrictCards from "../components/StrictCards.jsx";
import { stepName } from "../cockpit/navTree.js";
import { ONSITE_TABS } from "../research.js";
import Deliverable from "./Deliverable.jsx";
import { head, useProject } from "./ProjectPages.jsx";

const base = (code) => `/project/${encodeURIComponent(code)}`;
// 抽样记录的标题前缀：按现场观察录入，标题以“抽样”开头的归到 验证 页
export const SAMPLE_PREFIX = "抽样";
const REPORT_CODE = "D4";   // 内部编号只用来取交付件，界面不显示

// 页签：?tab= 记在地址里，任务卡、关联链接可直达某个页签
export function useTab(keys) {
  const [params, setParams] = useSearchParams();
  const t = params.get("tab");
  const tab = keys.includes(t) ? t : keys[0];
  const set = (k) => setParams((cur) => { const n = new URLSearchParams(cur); n.set("tab", k); return n; });   // 切页签 push：后退回上一页签（A187）
  return [tab, set];
}

export function Tabs({ label, tabs, tab, onTab }) {
  return (
    <div className="u-tabs" role="tablist" aria-label={label}>
      {tabs.map(([k, n]) => (
        <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => onTab(k)}>{n}</button>
      ))}
    </div>
  );
}

function useEvidences(code) {
  const [evs, setEvs] = useState(null);
  const [bad, setBad] = useState(false);
  const load = useCallback(() => {
    setBad(false);
    api.evidences(code).then(setEvs).catch(() => setBad(true));
  }, [code]);
  useEffect(load, [load]);
  return { evs, bad, load };
}

// 回收 › 资料：还缺的资料（资料清单基线里未提供的，逾期标红）+ 已回收的客户资料
// 六期 #1232：资料回收分段进度条（54 v4 BACKBAR）：已回收 / 未到期 / 逾期，纯 SVG，颜色一色一义
export function backSegments(received, items) {
  const late = items.filter((m) => m.overdue).length;
  return [
    { key: "ok", label: "已回收", value: received, color: "var(--ok)" },
    { key: "wait", label: "未到期", value: items.length - late, color: "var(--cyan)" },
    { key: "late", label: "逾期", value: late, color: "var(--crim)" },
  ];
}

export function BackBar({ parts }) {
  const total = parts.reduce((s, x) => s + x.value, 0);
  let x = 0;
  return (
    <div className="pnl pad mb8" aria-label="资料回收进度">
      <div className="sb"><b>资料回收</b><span className="sub mono">{parts[0].value} / {total}</span></div>
      <svg viewBox="0 0 100 4" width="100%" height="8" preserveAspectRatio="none" role="img" aria-label="资料回收分段进度条" className="mt6">
        <rect x="0" y="0" width="100" height="4" fill="var(--s3)" />
        {total > 0 && parts.map((p) => {
          const w = (p.value / total) * 100;
          const el = <rect key={p.key} x={x} y="0" width={w} height="4" fill={p.color} />;
          x += w;
          return el;
        })}
      </svg>
      <div className="row g14 mt6">
        {parts.map((p) => <span key={p.key} className="sub">{p.label} <span className="mono">{p.value}</span></span>)}
      </div>
    </div>
  );
}

function Missing({ code, received = 0 }) {
  const [d, setD] = useState(null);
  const [bad, setBad] = useState(false);
  const load = useCallback(() => {
    setBad(false);
    api.onsiteDaily(code).then(setD).catch(() => setBad(true));
  }, [code]);
  useEffect(load, [load]);
  if (bad) return <LoadFail what="还缺的资料" onRetry={load} />;
  if (!d) return <Loading inline />;
  const items = d.missing?.items || [];
  const late = items.filter((m) => m.overdue).length;
  return (
    <>
    <BackBar parts={backSegments(received, items)} />
    <section className="pnl pad" aria-label="还缺的资料">
      <div className="sb"><h2 className="h2">还缺的资料 {items.length}</h2>{late > 0 && <StatusChip tone="danger">逾期 {late}</StatusChip>}</div>
      {items.length ? (
        <div className="tbl-wrap">
          <table className="tbl" aria-label="还缺的资料清单">
            <thead><tr><th align="left">资料</th><th align="left">提供人</th><th align="left">约定</th></tr></thead>
            <tbody>
              {items.map((m) => (
                <tr key={m.name}><td>{m.name}</td><td>{m.provider}</td>
                  <td>{m.due_on ? m.due_on.slice(5) : "—"}{m.overdue && <> <StatusChip tone="danger">逾期</StatusChip></>}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <EmptyState title="资料都已回流">资料清单基线里没有未提供的项。</EmptyState>}
      <div className="sub mt8">逾期的自动进项目经理的“我的任务”，催收在本页“导入回收”栏起草，审过后登记已发。</div>
    </section>
    </>
  );
}

// 六期 #1232：抽样结果表（54 v4 n2-verify）——标题“抽样 · 控制点 · 样本编号 · 初判”拆列；
// 汇总 样本 / 不符合 / 原文留存（以“抽样”开头的资料原件条数，应为 0：只记结论和样本编号，不存配置原文）
export const VERDICTS = ["不符合", "部分符合", "符合"];
const VERDICT_CHIP = { 符合: "c-g", 部分符合: "c-a", 不符合: "c-r" };
export function parseSample(title) {
  const [, control = "", ids = "", verdict = ""] = title.split(/\s*·\s*/);
  return { control, ids, verdict: VERDICTS.includes(verdict) ? verdict : "" };
}

function SampleResults({ samples, raw }) {
  const rows = samples.map((e) => ({ code: e.code, ...parseSample(e.title) }));
  const bad = rows.filter((r) => r.verdict === "不符合").length;
  return (
    <section className="pnl pad" aria-label="抽样结果">
      <div className="row g14 mb8" aria-label="抽样汇总">
        <span className="sub">样本 <b className="mono">{rows.length}</b></span>
        <span className="sub">不符合 <b className="mono">{bad}</b></span>
        <span className="sub">原文留存 <b className="mono">{raw}</b></span>
        {raw > 0 && <StatusChip tone="danger">有原文留存，请删除只留结论</StatusChip>}
      </div>
      {rows.length ? (
        <div className="tbl-wrap">
          <table className="tbl" aria-label="抽样结果表">
            <thead><tr><th align="left">控制点</th><th align="left">样本编号</th><th align="left">符合性初判</th></tr></thead>
            <tbody>{rows.map((r) => (
              <tr key={r.code}><td>{r.control || "—"}</td><td className="mono">{r.ids || "—"}</td>
                <td>{r.verdict ? <span className={`u-chip ${VERDICT_CHIP[r.verdict]}`}>{r.verdict}</span> : <span className="sub">未写初判</span>}</td></tr>
            ))}</tbody>
          </table>
        </div>
      ) : <div className="sub">还没有抽样记录。</div>}
    </section>
  );
}

// issue 1595（A238）：现场调研（总成 5.13.3、5.15；演示 v10 p59-onsite）一页三页签 总览 · 场次 · 回收，默认场次。
// 原 回收（n2-back）、验证（n2-verify）并入本页；驻场日报下线（5.12.9，今日进度摘要在总览）；调研助手下线（陪填在场次里，5.13.4）。
// 总览：原六块收成矩阵上方一行数字链接（5.15.4），主图取证矩阵；数据只取 /research/*（唯一数据源，2.12）。
function OnsiteNumbers({ code }) {
  const [d, setD] = useState({});
  useEffect(() => {
    const put = (k) => (v) => setD((x) => ({ ...x, [k]: v }));
    api.research.sessions(code).then(put("s")).catch(() => {});   // 可忽略：取不到显示“—”，矩阵与各页签照常
    api.research.asks(code).then(put("a")).catch(() => {});   // 可忽略：取不到显示“—”，矩阵与各页签照常
    api.research.daily(code).then(put("d")).catch(() => {});   // 可忽略：取不到显示“—”，矩阵与各页签照常
  }, [code]);
  const b = `${base(code)}/n2-run`;
  const recv = d.s ? d.s.sessions.reduce((n, x) => n + (x.receivables || 0), 0) : null;
  const n = (v) => <b className="mono">{v ?? "—"}</b>;
  return (
    <div className="row g14 mb8" aria-label="现场调研数字">
      <span>今日场次 {n(d.d?.sessions)}</span><RelLink to={`${b}?tab=sess`}>场次</RelLink>
      <span className="sub">|</span>
      <span>未闭合追问 {n(d.a?.asks?.length)}</span><RelLink to={`${b}?tab=collect`}>追问清单</RelLink>
      <span className="sub">|</span>
      <span>应收待导入 {n(recv)} 份</span><RelLink to={`${b}?tab=collect`}>回收台账</RelLink>
    </div>
  );
}

// 转交其他部门（issue 1687，演示 v10 P9H.xfer）：部门取信息源地图的列（= 全景 › 干系人在用部门），原条闭合、对新部门生成追问
function AskTransfer({ code, ask, depts, onDone, onClose }) {
  const opts = depts.filter((n) => n !== ask.dept);
  const [dept, setDept] = useState(opts[0] || "");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const go = () => {
    setBusy(true); setErr("");
    api.research.askTransfer(code, ask.id, dept, note.trim()).then((r) => onDone(r.ask))
      .catch((e) => setErr(e?.message || "没有转交，请重试")).finally(() => setBusy(false));
  };
  return (
    <div className="pnl pad mt6" role="dialog" aria-label={`转交其他部门 · ${ask.code}`}>
      <b>转交其他部门 · {ask.code}</b>
      {opts.length ? (
        <div className="row g8 wrap mt6">
          <label className="sub">转给 <select value={dept} onChange={(e) => setDept(e.target.value)}>{opts.map((n) => <option key={n}>{n}</option>)}</select></label>
          <label className="sub">补充说明 <input value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} /></label>
          <button type="button" className="u-btn sm" onClick={onClose}>取消</button>
          <button type="button" className="u-btn sm pri" disabled={busy || !dept} onClick={go}>转交</button>
        </div>) : <div className="sub mt6">没有别的在用部门；部门在 项目全景 › 干系人 增删。</div>}
      {err && <div className="err sub" role="alert">{err}</div>}
    </div>
  );
}

// 已闭合追问（issue 1687，演示 v10 P9H.folclosed）：闭合与放弃的，列来源、闭合日期与方式
function ClosedAsks({ code, onClose }) {
  const [d, setD] = useState(null);
  const [bad, setBad] = useState(false);
  const load = useCallback(() => { setBad(false); api.research.asksDone(code).then(setD).catch(() => setBad(true)); }, [code]);
  useEffect(load, [load]);
  const rows = d?.asks || [];
  return (
    <div className="pnl pad mt8" role="dialog" aria-label="已闭合追问">
      <div className="row g8"><b>已闭合追问 · {d ? rows.length : "—"} 条</b><span className="f1" /><button type="button" className="u-btn sm" onClick={onClose}>关闭</button></div>
      {bad ? <LoadFail what="已闭合追问" onRetry={load} /> : !d ? <Loading inline /> : rows.length ? (
        <div className="mt8"><div className="tbl-wrap">
          <table className="tbl" aria-label="已闭合追问表">
            <thead><tr><th align="left">编号</th><th align="left">检查点</th><th align="left">来源</th><th align="left">部门</th><th align="left">闭合日期 · 方式</th></tr></thead>
            <tbody>{rows.map((a) => (
              <tr key={a.id}><td className="mono">{a.code}</td><td>{a.checkpoint || "—"}</td><td>{a.kind_name || "—"}</td><td>{a.dept || "—"}</td>
                <td>{a.closed_at ? a.closed_at.slice(5, 10) : "—"} · {a.status === "dropped" ? "放弃" : "闭合"}{a.reason ? `（${a.reason}）` : ""}</td></tr>))}
            </tbody>
          </table>
        </div></div>) : <div className="sub mt8">还没有闭合的追问。</div>}
    </div>
  );
}

// 回收 › 追问清单（5.12.10、5.15.4）：未闭合的，派到下一场或书面追问表；访谈后待确认（PostInterview）并在这里
function AskList({ code }) {
  const [d, setD] = useState(null);
  const [bad, setBad] = useState(false);
  const [depts, setDepts] = useState([]);
  const [xfer, setXfer] = useState(null);
  const [closed, setClosed] = useState(false);
  const [msg, setMsg] = useState("");
  const load = useCallback(() => { setBad(false); api.research.asks(code).then(setD).catch(() => setBad(true)); }, [code]);
  useEffect(load, [load]);
  useEffect(() => { api.prepMap(code).then((m) => setDepts(m?.departments || [])).catch(() => {}); }, [code]);   // 可忽略：取不到时转交面板提示没有部门
  const asks = d?.asks || [];
  const done = (n) => { setXfer(null); setMsg(`已转交 ${n.dept}，生成追问 ${n.code}`); load(); };
  return (
    <section className="pnl pad mt8" aria-label="追问清单">
      <div className="row g8 mb8"><b>追问清单</b> <span className="sub">未闭合 {d ? asks.length : "—"}</span><span className="f1" />
        <button type="button" className="u-btn sm" aria-expanded={closed} onClick={() => setClosed(!closed)}>已闭合追问</button></div>
      {msg && <div className="sub mb8" role="status">{msg}</div>}
      {closed && <ClosedAsks code={code} onClose={() => setClosed(false)} />}
      {bad ? <LoadFail what="追问清单" onRetry={load} /> : !d ? <Loading inline /> : asks.length ? (
        <ul className="lst">{asks.map((a) => (
          <li key={a.id}><span className="mono">{a.code}</span> {a.kind_name} · {a.checkpoint} · {a.dept || "—"} · {a.written ? "书面追问表" : "下一场会前"}{a.text ? ` · ${a.text}` : ""}
            {" "}<button type="button" className="u-btn sm" onClick={() => setXfer(xfer === a.id ? null : a.id)}>转交其他部门</button>
            {xfer === a.id && <AskTransfer code={code} ask={a} depts={depts} onDone={done} onClose={() => setXfer(null)} />}</li>))}
        </ul>) : <div className="sub">没有未闭合的追问。</div>}
      <div className="sub mt8">访谈后待确认：只问访谈后才知道的（矛盾定案、口径敏感点、低置信确认、启动会待定项）。</div>
      <PostInterview code={code} />
    </section>
  );
}

// 回收与汇总（5.13.3、5.15.2～5.15.4；issue 1505 E4）：离线记录唯一导入处。
// hero 四环 + 到货曲线 + 投放区（资料回流 = 统一导入面板）；页签满宽 台账 / 问卷汇总 / 访谈汇总 / 观察汇总 / 追问清单；底部 回收完成 关口逐条
function CollectTab({ p, evs, onChange }) {
  const [params, setParams] = useSearchParams();
  const v = params.get("v");
  const sub = COLLECT_SUBS.some(([k]) => k === v) ? v : "ledger";
  const setSub = (k) => setParams((cur) => { const n = new URLSearchParams(cur); n.set("v", k); return n; });
  const [sum, sumBad, loadSum] = useCollectSummary(p.code);
  const live = (evs || []).filter((e) => e.status !== "deleted");
  const docs = (evs || []).filter((e) => e.kind === "document");
  const notes = (evs || []).filter((e) => e.kind === "interview" || (e.kind === "observation" && !e.title?.startsWith(SAMPLE_PREFIX)));
  const samples = live.filter((e) => e.kind === "observation" && e.title?.startsWith(SAMPLE_PREFIX));
  if (p.tier === "strict") {
    return (
      <>
        <StrictCards code={p.code} onChange={onChange} />
        <div className="pnl pad sub mt8" role="note">严格保护不录纪要与观察，现场记录在客户现场去标识后按摘要卡提交。</div>
      </>
    );
  }
  const changed = () => { onChange?.(); loadSum(); };
  const drop = <MaterialImport code={p.code} onChange={changed} />;
  return (
    <>
      {sumBad ? <><LoadFail what="回收进度" onRetry={loadSum} />{drop}</> : !sum ? <Loading inline /> : <CollectHero sum={sum} drop={drop} />}
      <SubTabs sub={sub} onSub={setSub} counts={sum ? { asks: sum.asks.length } : {}} />
      {sub === "ledger" && (
        <>
          <Missing code={p.code} received={evs ? docs.filter((e) => e.status !== "deleted").length : 0} />
          <MissingFacts code={p.code} />
          <Evidence code={p.code} strict={false} only="document" items={evs && docs} onChange={onChange} />
          <Evidence code={p.code} strict={false} only="note" items={evs && notes} onChange={onChange} />
          {p.depth === "deep" && evs && (
            <SampleResults samples={samples} raw={live.filter((e) => e.kind === "document" && e.title?.startsWith(SAMPLE_PREFIX)).length} />)}
        </>
      )}
      {["survey", "interview", "observe"].includes(sub) && <CollectDigest code={p.code} kind={sub} />}
      {sub === "asks" && <AskList code={p.code} />}
      {sum && <CollectGate gate={sum.gate} />}
    </>
  );
}

const ONSITE_KEYS = ["sess", ...ONSITE_TABS.map(([k]) => k).filter((k) => k !== "sess")];   // keys[0] 为默认页签
export function OnsiteRunPage({ code }) {
  const { p, error, load } = useProject(code);
  const { evs, bad, load: loadEvs } = useEvidences(code);
  const [tab, setTab] = useTab(ONSITE_KEYS);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const b = base(p.code);
  const reload = () => { load(); loadEvs(); };
  return (
    <>
      {head(p, stepName("n2-run", p.depth) || "现场调研")}
      <Tabs label="现场调研页签" tab={tab} onTab={setTab} tabs={ONSITE_TABS} />
      {tab === "ov" && (
        <>
          <OnsiteNumbers code={p.code} />
          <ResearchOverview code={p.code} />
        </>
      )}
      {tab === "sess" && <SessionsTab code={p.code} tier={p.tier} />}
      {tab === "collect" && (
        <>
          {bad && <LoadFail what="回收记录" onRetry={loadEvs} />}
          <CollectTab p={p} evs={evs} onChange={reload} />
          <div className="row mt8">
            <RelLink to={`${b}/change`}>交付管理 › 变更登记册（范围类）</RelLink>
            <RelLink to={`${b}/n3-facts`}>中期汇报 › 事实（受回收影响）</RelLink>
            <RelLink to="/my-tasks">我的任务</RelLink>
          </div>
        </>
      )}
    </>
  );
}

// 报告 › 专家审阅：评审意见里专家来源的，逐条在工作台对应段落采纳 / 不采纳；专家从“我的任务”进来
function ExpertReview({ code, dcode, onOpen }) {
  const [r, setR] = useState(null);
  const [bad, setBad] = useState(false);
  const load = useCallback(() => {
    setBad(false);
    api.comments(code, dcode).then(setR).catch(() => setBad(true));
  }, [code, dcode]);
  useEffect(load, [load]);
  if (bad) return <LoadFail what="专家审阅意见" onRetry={load} />;
  if (!r) return <Loading inline />;
  const items = (r.items || []).filter((x) => x.source === "expert");
  const open = items.filter((x) => x.status === "open").length;
  return (
    <section className="pnl pad" aria-label="专家审阅">
      <div className="sb">
        <h2 className="h2">专家审阅意见 {items.length}</h2>
        {open > 0 ? <StatusChip tone="warn">待处理 {open}</StatusChip> : items.length > 0 && <StatusChip tone="ok">已全部处理</StatusChip>}
      </div>
      {items.length ? (
        <ul className="lst">
          {items.map((x) => (
            <li key={x.key} className="sb">
              <span>{x.seq != null ? <span className="sub">第 {x.seq} 章 · </span> : <span className="sub">全文 · </span>}{x.text}</span>
              <span className="sub">{x.status === "open" ? "待处理" : x.status === "adopted" ? "已采纳" : "不采纳"}</span>
            </li>
          ))}
        </ul>
      ) : <EmptyState title="还没有专家审阅意见">提交内部评审后，知识专家在“我的任务”里审阅，意见挂到对应段落。</EmptyState>}
      {open > 0 && <div className="row mt8"><button type="button" className="u-btn sm" onClick={onOpen}>去工作台逐条处理</button></div>}
    </section>
  );
}

// 中期汇报 › 报告：差距分析报告一个交付件三侧面
export function ReportPage({ code }) {
  const { p, error, load } = useProject(code);
  const [tab, setTab] = useTab(["wb", "judge", "expert"]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const d = (p.deliverables || []).find((x) => x.code === REPORT_CODE && !x.dropped);
  const b = base(p.code);
  return (
    <>
      {head(p, stepName("n3-report", p.depth) || "报告")}
      {!d ? (
        <EmptyState title="本项目没有这份报告">本产品不出差距分析 / 现状评估报告，或已由项目经理去掉。<Link to={`${b}/docs`}>看交付件清单</Link></EmptyState>
      ) : (
        <>
          <Tabs label="报告页签" tab={tab} onTab={setTab} tabs={[["wb", "工作台"], ["judge", "判定例外"], ["expert", "专家审阅"]]} />
          {tab === "wb" && <Deliverable code={p.code} dcode={d.code} />}
          {tab === "judge" && (
            <>
              <div className="pnl pad sub" role="note">程序已对全部评估项初判，这里只看需你看的例外；事实错了回 中期汇报 › 事实 改，报告受影响段落自动重算。</div>
              <GapJudgement code={p.code} />
              {/* 六期 #1180：专家判断台（六类判断 + 签署入口）从四期分析页搬来 */}
              <AnalysisDesk code={p.code} />
            </>
          )}
          {tab === "expert" && <ExpertReview code={p.code} dcode={d.code} onOpen={() => setTab("wb")} />}
        </>
      )}
      <div className="row mt8">
        <RelLink to={`${b}/n3-facts`}>中期汇报 › 事实</RelLink>
        <RelLink to={`${b}/n3-slides`}>中期汇报 › 材料</RelLink>
        <RelLink to="/my-tasks">我的任务（专家审阅）</RelLink>
      </div>
    </>
  );
}
