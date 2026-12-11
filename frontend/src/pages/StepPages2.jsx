// 六期 #1147 第二批：现场访谈 › 回收、验证（深度档），中期汇报 › 报告（总成 5.3，示意 54 v4 `#n2-back` `#n2-verify` `#n3-report`），替换占位页。
// 只复用已有接口与组件，不加接口、不加迁移：
// 回收 = 资料（还缺的资料取驻场日报 GET /onsite/daily；严格档为摘要卡）｜纪要与观察（证据）｜访谈后待确认（PostInterview，从 中期汇报 › 事实 搬来）；
// 验证 = 抽样记录按现场观察录入，只记结论与样本编号、不存配置原文，结论进事实清单；
// 报告 = 差距分析报告一个交付件三侧面：工作台（交付件页）｜判定例外（差距判定清单，从 事实 搬来）｜专家审阅（评审意见里专家来源的）。
import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api } from "../api.js";
import { LoadFail, Loading, ProjectLoading } from "../components/common.jsx";
import AnalysisDesk from "../components/AnalysisDesk.jsx";
import Evidence from "../components/Evidence.jsx";
import GapJudgement from "../components/GapJudgement.jsx";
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
  const set = (k) => setParams((cur) => { const n = new URLSearchParams(cur); n.set("tab", k); return n; }, { replace: true });
  return [tab, set];
}

export function Tabs({ label, tabs, tab, onTab }) {
  return (
    <div className="tabs" role="tablist" aria-label={label}>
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
function Missing({ code }) {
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
      <div className="sub mt8">逾期的自动进项目经理的“我的任务”，催收在 交付管理 › 计划与人日 发出。</div>
    </section>
  );
}

// 现场访谈 › 回收：本阶段要回到平台的全部东西——资料、纪要与观察、访谈后待确认
export function BackPage({ code }) {
  const { p, error, load } = useProject(code);
  const { evs, bad, load: loadEvs } = useEvidences(code);
  const [tab, setTab] = useTab(["docs", "obs", "follow"]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const strict = p.tier === "strict";
  // 抽样记录（深度档 验证 页）不在这里重复列
  const items = (kinds) => (evs || []).filter((e) => kinds.includes(e.kind) && !(e.kind === "observation" && e.title?.startsWith(SAMPLE_PREFIX)));
  const reload = () => { load(); loadEvs(); };
  const b = base(p.code);
  return (
    <>
      {head(p, stepName("n2-back", p.depth) || "回收")}
      <Tabs label="回收页签" tab={tab} onTab={setTab}
        tabs={[["docs", strict ? "摘要卡" : "资料"], ["obs", "纪要与观察"], ["follow", "访谈后待确认"]]} />
      {bad && <LoadFail what="回收记录" onRetry={loadEvs} />}
      {tab === "docs" && (strict ? <StrictCards code={p.code} onChange={load} /> : (
        <>
          <Missing code={p.code} />
          <MissingFacts code={p.code} />
          <Evidence code={p.code} strict={false} only="document" items={evs && items(["document"])} onChange={reload} />
        </>
      ))}
      {tab === "obs" && (strict
        ? <div className="pnl pad sub" role="note">严格档不录纪要与观察，现场记录在客户现场去标识后按摘要卡提交。</div>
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

// 现场访谈 › 验证（深度档）：按控制点抽样，只记结论与样本编号，不存配置原文；结论进事实清单，只做符合性初判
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
        <EmptyState title="本项目不做技术抽样验证">验证只在深度档有；标准档的现场核对在 现场访谈 › 现场 和 回收 里完成。</EmptyState>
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
          <li>客户同意抽样范围后开始；样本数在深度档上限内，不登记变更。</li>
          <li>点“录入纪要 / 观察”，类别选“现场观察”，标题写“{SAMPLE_PREFIX} · 控制点 · 样本编号”（如 {SAMPLE_PREFIX} · 生产取数审批 · SMP-01～08）。</li>
          <li>正文只写抽样方法和结论（如“抽 8 张，6 张无审批记录”），不贴配置原文、截图、IP、账号。</li>
          <li>结论进事实清单（来源标“抽样”），只做符合性初判，不做测评结论。</li>
        </ol>
      </section>
      {bad && <LoadFail what="抽样记录" onRetry={loadEvs} />}
      {p.tier === "strict"
        ? <div className="pnl pad sub" role="note">严格档抽样结论在客户现场去标识后按摘要卡提交，见 回收 › 摘要卡。</div>
        : <Evidence code={p.code} strict={false} only="note" items={evs && samples} onChange={() => { load(); loadEvs(); }} />}
      <div className="row mt8">
        <RelLink to={`${b}/n3-facts`}>中期汇报 › 事实（来源 抽样）</RelLink>
        <RelLink to={`${b}/n2-back`}>现场访谈 › 回收</RelLink>
      </div>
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
      {open > 0 && <div className="row mt8"><button type="button" className="btn sm" onClick={onOpen}>去工作台逐条处理</button></div>}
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
