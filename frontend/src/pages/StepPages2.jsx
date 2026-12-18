// 六期 #1147 第二批：现场访谈 › 回收、验证（深度交付），中期汇报 › 报告（总成 5.3，示意 54 v4 `#n2-back` `#n2-verify` `#n3-report`）。
// 只复用已有接口与组件，不加接口、不加迁移：
// 回收 = 资料（还缺的资料取驻场日报 GET /onsite/daily；严格保护为摘要卡）｜纪要与观察（证据）｜访谈后待确认（PostInterview，从 中期汇报 › 事实 搬来）；
// 验证 = 抽样记录按现场观察录入，只记结论与样本编号、不存配置原文，结论进事实清单；
// 报告 = 差距分析报告一个交付件三侧面：工作台（交付件页）｜判定例外（差距判定清单，从 事实 搬来）｜专家审阅（评审意见里专家来源的）。
import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api.js";
import { LoadFail, Loading, ProjectLoading } from "../components/common.jsx";
import AnalysisDesk from "../components/AnalysisDesk.jsx";
import Evidence from "../components/Evidence.jsx";
import GapJudgement from "../components/GapJudgement.jsx";
import MaterialImport from "../components/MaterialImport.jsx";   // 六期 #1232 导入栏（收口 #1204 A108）
import OnsiteDaily from "../components/OnsiteDaily.jsx";
import Survey from "../components/Survey.jsx";
import OnsiteRecord from "../components/OnsiteRecord.jsx";   // 六期 #1232 第三批（收口 #1204 A109/C11）
import { ResearchOverview, SessionsTab } from "../components/OnsiteResearch.jsx";   // 六期 v3.5 5.15（#1587）场次两段、取证矩阵、收工确认
import { EmptyState, RelLink, StatusChip } from "../components/kit.jsx";
import { MissingFacts } from "./FactsPage.jsx";   // 六期 #1186 事实清单标缺证的进回收
import PostInterview from "../components/PostInterview.jsx";
import StrictCards from "../components/StrictCards.jsx";
import { stepName } from "../cockpit/navTree.js";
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

// 现场访谈 › 回收：本阶段要回到平台的全部东西——资料、观察（含访谈纪要）、访谈后待确认
export function BackPage({ code }) {
  const { p, error, load } = useProject(code);
  const { evs, bad, load: loadEvs } = useEvidences(code);
  const [tab, setTab] = useTab(["docs", "obs", "follow"]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const strict = p.tier === "strict";
  // 抽样记录（深度交付 验证 页）不在这里重复列
  const items = (kinds) => (evs || []).filter((e) => kinds.includes(e.kind) && !(e.kind === "observation" && e.title?.startsWith(SAMPLE_PREFIX)));
  const reload = () => { load(); loadEvs(); };
  const b = base(p.code);
  return (
    <>
      {head(p, stepName("n2-back", p.depth) || "回收")}
      <Tabs label="回收页签" tab={tab} onTab={setTab}
        tabs={[["docs", strict ? "摘要卡" : "资料"], ["obs", "观察"], ["follow", "访谈后待确认"]]} />
      {bad && <LoadFail what="回收记录" onRetry={loadEvs} />}
      {tab === "docs" && (strict ? <StrictCards code={p.code} onChange={load} /> : (
        <>
          <MaterialImport code={p.code} onChange={reload} />
          <Missing code={p.code} received={evs ? items(["document"]).filter((e) => e.status !== "deleted").length : 0} />
          <MissingFacts code={p.code} />
          <Evidence code={p.code} strict={false} only="document" items={evs && items(["document"])} onChange={reload} />
        </>
      ))}
      {tab === "obs" && (strict
        ? <div className="pnl pad sub" role="note">严格保护不录纪要与观察，现场记录在客户现场去标识后按摘要卡提交。</div>
        : <Evidence code={p.code} strict={false} only="note" items={evs && items(["interview", "observation"])} onChange={reload} />)}
      {tab === "follow" && (
        <>
          <div className="pnl pad sub" role="note">只问访谈后才知道的：矛盾定案、口径敏感点、低置信确认、启动会待定项。没有题目时这里为空。</div>
          <PostInterview code={p.code} />
        </>
      )}
      <div className="row mt8">
        <RelLink to={`${b}/change`}>交付管理 › 变更登记册（范围类）</RelLink>
        <RelLink to={`${b}/n3-facts`}>中期汇报 › 事实（受回收影响）</RelLink>
        <RelLink to="/my-tasks">我的任务</RelLink>
        <RelLink to={`${b}/docs`}>交付管理 › 交付件</RelLink>
      </div>
    </>
  );
}

// 现场访谈 › 验证（深度交付）：按控制点抽样，只记结论与样本编号，不存配置原文；结论进事实清单，只做符合性初判
export function VerifyPage({ code }) {
  const { p, error, load } = useProject(code);
  const { evs, bad, load: loadEvs } = useEvidences(code);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const b = base(p.code);
  const title = stepName("n2-verify", p.depth) || "现场访谈 › 验证";
  if (p.depth !== "deep") {
    return (
      <>
        {head(p, title)}
        <EmptyState title="本项目不做技术抽样验证">验证只在深度交付有；标准深度的现场核对在 现场访谈 › 现场 和 回收 里完成。</EmptyState>
      </>
    );
  }
  const samples = (evs || []).filter((e) => e.kind === "observation" && e.title?.startsWith(SAMPLE_PREFIX));
  return (
    <>
      {head(p, title)}
      <section className="pnl pad" aria-label="抽样怎么记">
        <h2 className="h2">抽样怎么记</h2>
        <ol className="lst">
          <li>客户同意抽样范围后开始；样本数在深度交付上限内，不登记变更。</li>
          <li>点“录入纪要 / 观察”，类别选“现场观察”，标题写“{SAMPLE_PREFIX} · 控制点 · 样本编号 · 初判”（如 {SAMPLE_PREFIX} · 生产取数审批 · SMP-01～08 · 不符合）。</li>
          <li>正文只写抽样方法和结论（如“抽 8 张，6 张无审批记录”），不贴配置原文、截图、IP、账号。</li>
          <li>结论进事实清单（来源标“抽样”），只做符合性初判，不做测评结论。</li>
        </ol>
      </section>
      {bad && <LoadFail what="抽样记录" onRetry={loadEvs} />}
      {evs && p.tier !== "strict" && <SampleResults samples={samples} raw={(evs || []).filter((e) => e.kind === "document" && e.status !== "deleted" && e.title?.startsWith(SAMPLE_PREFIX)).length} />}
      {p.tier === "strict"
        ? <div className="pnl pad sub" role="note">严格保护抽样结论在客户现场去标识后按摘要卡提交，见 回收 › 摘要卡。</div>
        : <Evidence code={p.code} strict={false} only="note" items={evs && samples} onChange={() => { load(); loadEvs(); }} />}
      <div className="row mt8">
        <RelLink to={`${b}/n3-facts`}>中期汇报 › 事实（来源 抽样）</RelLink>
        <RelLink to={`${b}/n2-back`}>现场访谈 › 回收</RelLink>
      </div>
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

// 六期 issue 1360：现场 › 总览（54 v4 n2-run ov）六块 + 场次表，只用已有接口：
// 场次 = 驻场日报的已访谈 / 日程总场次；本场先确认 = 议程里需当场确认的题（矛盾、无证据、开放）中已有确认事实的；
// 题目覆盖率 = 有答案的题 / 议程题数，未问的转 回收 › 访谈后待确认；访谈中新增 = 驻场期间新到资料 + 现场疑点；还缺资料取资料台账。
const FIRST = new Set(["conflict", "insufficient", "open"]);
export function onsiteStats(agenda, facts) {
  const first = new Set();
  for (const r of agenda?.roles || []) for (const q of r.agenda || []) if (FIRST.has(q.reason)) first.add(q.qid);
  const live = (facts || []).filter((f) => f.fact_status !== "superseded");
  const answered = new Set(live.filter((f) => f.value || f.text).map((f) => f.qid));
  const settled = new Set(live.filter((f) => f.fact_status === "confirmed" || f.fact_status === "auto").map((f) => f.qid));
  const total = agenda?.counts?.questions || 0;
  return {
    first: first.size, firstDone: [...first].filter((q) => settled.has(q)).length,
    coverage: total ? Math.round((Math.min(answered.size, total) / total) * 100) : null,
    unasked: Math.max(total - answered.size, 0),
  };
}

function OnsiteOverview({ code, recs }) {
  const [d, setD] = useState({});
  useEffect(() => {
    const put = (k) => (v) => setD((x) => ({ ...x, [k]: v }));
    const bad = (k) => () => setD((x) => ({ ...x, [k]: false }));
    api.onsiteDaily(code).then(put("daily")).catch(bad("daily"));
    api.surveyAgenda(code).then(put("agenda")).catch(bad("agenda"));
    api.surveyFacts(code).then(put("facts")).catch(bad("facts"));
    api.interviewSaved(code).then(put("saved")).catch(bad("saved"));
  }, [code]);
  const iv = d.daily?.interviews;
  const st = d.agenda && d.facts ? onsiteStats(d.agenda, d.facts) : null;
  const added = d.daily ? (d.daily.materials?.total || 0) + (d.daily.conflicts?.total || 0) : null;
  const pct = (a, b) => (b ? (a / b) * 100 : 0);
  const kpi = (cap, v, sub, bar, color = "var(--ok)") => (
    <div className="pnl pad">
      <div className="cap">{cap}</div><div className="kpi-v mono">{v}</div>
      {bar != null && (
        <svg viewBox="0 0 100 4" width="100%" height="6" preserveAspectRatio="none" aria-hidden="true">
          <rect x="0" y="0" width="100" height="4" fill="var(--s3)" /><rect x="0" y="0" width={bar} height="4" fill={color} />
        </svg>
      )}
      <div className="sub">{sub}</div>
    </div>
  );
  const done = new Set((recs || []).map((e) => e.interviewee_role).filter(Boolean));
  const sessions = d.saved?.sessions || [];
  return (
    <>
      <div className="kpis ov6 mb8" aria-label="现场总览">
        {kpi("场次", iv ? `${iv.done} / ${iv.total}` : "—", "已访谈 / 日程", iv ? pct(iv.done, iv.total) : null)}
        {kpi("本场先确认", st ? `${st.firstDone} / ${st.first}` : "—", "已有确认事实", st ? pct(st.firstDone, st.first) : null)}
        {kpi("题目覆盖率", st?.coverage == null ? "—" : `${st.coverage}%`, "有答案的题 / 议程题数", st?.coverage ?? null, "var(--cyan)")}
        {kpi("未问转补充", st ? st.unasked : "—", <RelLink to={`${base(code)}/n2-back?tab=follow`}>回收 › 访谈后待确认</RelLink>)}
        {kpi("访谈中新增", added ?? "—", d.daily ? `资料 ${d.daily.materials?.total || 0} · 疑点 ${d.daily.conflicts?.total || 0}` : "驻场日报")}
        {kpi("还缺资料", d.daily ? d.daily.missing?.count || 0 : "—",
          <>{d.daily?.missing?.overdue ? `逾期 ${d.daily.missing.overdue} · ` : ""}<RelLink to={`${base(code)}/change`}>超范围记变更</RelLink></>)}
      </div>
      {(d.daily === false || d.agenda === false || d.facts === false) && <div className="sub err" role="alert">部分现场数据没取到，稍后刷新。</div>}
      <section className="pnl pad" aria-label="现场场次区">
        <div className="mb8"><b>场次</b></div>
        {d.saved === undefined ? <Loading inline /> : sessions.length ? (
          <div className="tbl-wrap">
            <table className="tbl" aria-label="现场场次">
              <thead><tr><th align="left">场次</th><th align="left">受访</th><th align="left">时间</th><th align="left">状态</th></tr></thead>
              <tbody>
                {sessions.map((x, i) => (
                  <tr key={`${x.role}-${x.date}-${x.start}`}>
                    <td className="mono">S-{String(i + 1).padStart(2, "0")}</td>
                    <td>{x.role} · {x.name}</td>
                    <td className="mono">{x.date.slice(5)} {x.start}-{x.end}</td>
                    <td>{done.has(x.role) ? <StatusChip tone="ok">已记录</StatusChip> : <StatusChip tone="muted">未开始</StatusChip>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <div className="sub">还没排日程：在 访谈准备 › 日程 排好后列在这里。</div>}
        <div className="sub mt6">同一时段两组并行时按组区分，记录锁在记录人手上。</div>
      </section>
    </>
  );
}

// 六期 #1232：现场访谈 › 现场（54 v4 n2-run）：总览 ｜ 访谈记录 ｜ 观察 ｜ 驻场日报；现场录入用调研助手（全屏）
export function OnsiteRunPage({ code }) {
  const { p, error, load } = useProject(code);
  const { evs, bad, load: loadEvs } = useEvidences(code);
  const [tab, setTab] = useTab(["ov", "sess", "survey", "rec", "obs", "daily"]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const b = base(p.code);
  const live = (evs || []).filter((e) => e.status !== "deleted");
  const recs = live.filter((e) => e.kind === "interview");
  const obs = live.filter((e) => e.kind === "observation" && !e.title?.startsWith(SAMPLE_PREFIX));
  const reload = () => { load(); loadEvs(); };
  const strict = p.tier === "strict";
  return (
    <>
      {head(p, stepName("n2-run", p.depth) || "现场")}
      <Tabs label="现场页签" tab={tab} onTab={setTab} tabs={[["ov", "总览"], ["sess", "场次"], ["survey", "调研助手"], ["rec", "访谈记录"], ["obs", "观察"], ["daily", "驻场日报"]]} />
      {bad && <LoadFail what="现场记录" onRetry={loadEvs} />}
      {tab === "ov" && (
        <>
          <ResearchOverview code={p.code} />
          <OnsiteOverview code={p.code} recs={evs ? recs : null} />
          <div className="pnl pad mt8" role="note">现场访谈与观察用 <Link to={`${b}/n2-run?tab=survey`}>调研助手</Link> 页签；离线时现场填表，回来在 <RelLink to={`${b}/n2-back`}>现场访谈 › 回收</RelLink> 导入。</div>
        </>
      )}
      {(tab === "rec" || tab === "obs") && (strict
        ? <div className="pnl pad sub" role="note">严格保护不录纪要与观察，现场记录在客户现场去标识后按摘要卡提交。</div>
        : <>
          {tab === "rec" && <OnsiteRecord code={p.code} onDone={reload} />}
          <Evidence code={p.code} strict={false} only="note" items={evs && (tab === "rec" ? recs : obs)} onChange={reload} />
        </>)}
      {tab === "survey" && <Survey code={p.code} tier={p.tier} />}{/* #1236：调研助手全屏页 /survey 下线，并入本页页签 */}
      {tab === "sess" && <SessionsTab code={p.code} />}
      {tab === "daily" && <OnsiteDaily code={p.code} base={b} />}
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
