// 六期 #1751：知识中心 › 产品页（总成 6.6；60-v10 kprod）。从知识全景产品视图进（地址 ?view=product&product=SOC&page=product），
// 不加左栏项。四层：页头指标 → 三层说明与黄金样例 → 六个页签（每行标出自哪一层）。只读；唯一动作是知识管理员的
// “待审基线候选 N → 版本与审批”（后端只给知识管理员这个字段，其他角色不显示）。
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";
import RelLink from "../components/RelLink.jsx";

const TABS = [["scope", "范围"], ["roles", "分工"], ["questions", "问卷"], ["observe", "观察"], ["docs", "资料"], ["outputs", "交付件结构"]];
const Layer = ({ v }) => <span className="u-chip o">{v}</span>;
const COLS = {
  scope: [["控制项", (r) => r.control ? <><span className="mono">{r.control}</span> {r.name}</> : r.name],
    ["检查点", (r) => r.checkpoints ?? "—"], ["必选", (r) => (r.required ? "是" : "否")]],
  roles: [["受访角色", (r) => r.role], ["关注", (r) => r.focus.join(" · ")], ["时长（分钟）", (r) => r.minutes ?? "—"]],
  questions: [["检查点", (r) => <span className="mono">{r.checkpoint}</span>], ["目标", (r) => r.objective || "—"],
    ["状态", (r) => <span className="u-chip">{r.status === "题库" ? `题库 ${r.questions} 题` : "空槽 · 项目里由 Agent 补题"}</span>]],
  observe: [["题号", (r) => <span className="mono">{r.qid}</span>], ["控制项", (r) => <span className="mono">{r.control}</span>]],
  docs: [["编号", (r) => <span className="mono">{r.id}</span>], ["资料", (r) => r.name], ["提供方", (r) => r.provider],
    ["必需", (r) => (r.required ? "是" : "否")]],
  outputs: [["交付件", (r) => <><span className="mono">{r.code}</span> {r.title}</>], ["阶段", (r) => r.stage],
    ["审阅级", (r) => r.review || "—"]],
};
const EMPTY = { observe: "题库里还没有现场观察题（获取渠道“现场”）。" };

export default function KbProduct({ code }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [tab, setTab] = useState("scope");
  const [reload, setReload] = useState(0);   // #1869 AC-kprod-03：主接口出错可重试
  useEffect(() => { setData(null); setError(null); api.kbProduct(code).then(setData).catch(setError); }, [code, reload]);
  // 没有这个产品（404）不给重试，直接说明；其他错误给“产品页：这部分没取到 · 重试”
  if (!data && error?.status === 404) return <EmptyState title="没有这个产品">{error.message || "产品目录里没有这个产品代号。"}</EmptyState>;
  if (!data) return <Loading error={error} what="产品页" onRetry={error ? () => setReload((n) => n + 1) : undefined} />;
  const { coverage: cov, baseline: b } = data;
  const rows = data.tabs[tab];
  const cols = COLS[tab];
  return (
    <>
      <PageHeader cap="知识中心 · 业务角色" title={`${data.code} ${data.name}`} desc="产品基线：范围、分工、选题；维护人知识管理员，升版走版本与审批。">
        <Link className="u-btn" to={`/kb/panorama?view=product&product=${encodeURIComponent(data.code)}`}>← 知识全景</Link>
      </PageHeader>
      <div className="kpis" aria-label="产品指标">
        <div className="pnl pad"><div className="kpi-v">{cov.rate}%</div><div className="sub">题库覆盖率 · 有槽位题的检查点 {cov.covered} / {cov.total}</div></div>
        <div className="pnl pad"><div className="kpi-v">{b.version}</div>
          <div className="sub">基线版本{b.expert_review === "pending" ? " · 待专家复核" : ""}{b.pack ? ` · 模板包 ${b.pack.version}（${b.pack.date} 生效）` : ""}</div></div>
        <div className="pnl pad"><div className="kpi-v">{data.in_use}</div><div className="sub">在用项目</div></div>
        {data.candidates != null && (
          <div className="pnl pad"><div className="kpi-v">{data.candidates}</div>
            <div className="sub"><RelLink to="/settings/rules?tab=ver">待审基线候选 {data.candidates} · 版本与审批</RelLink></div></div>
        )}
      </div>
      <div className="grid-side g12">
        <section className="pnl pad" aria-label="页签">
          <div className="u-tabs" role="tablist" aria-label="产品页签">
            {TABS.map(([k, label]) => (
              <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : undefined} onClick={() => setTab(k)}>{label}</button>
            ))}
          </div>
          {rows.length ? (
            <div className="tbl-wrap">
              <table className="tbl" aria-label={TABS.find(([k]) => k === tab)[1]}>
              <thead><tr>{cols.map(([h]) => <th key={h}>{h}</th>)}<th>层</th></tr></thead>
              <tbody>{rows.map((r, i) => <tr key={i}>{cols.map(([h, f]) => <td key={h}>{f(r)}</td>)}<td><Layer v={r.layer} /></td></tr>)}</tbody>
            </table></div>
          ) : <EmptyState title="暂无">{EMPTY[tab] || "产品配置里还没有这一项。"}</EmptyState>}
          {tab === "outputs" && <div className="sub">产出口径统一为差距分析、符合性初判、整改建议。</div>}
        </section>
        <section className="pnl pad" aria-label="黄金样例">
          <div className="cap">黄金样例 · 只作参照，与模板分开</div>
          {data.samples.length
            ? <ul className="lst">{data.samples.map((s) => <li key={s.key}>{s.title}</li>)}</ul>
            : <EmptyState title="还没有黄金样例">由知识管理员随产品模板包登记（kind: sample）。</EmptyState>}
          <div className="sub">样例不参与生成；模板改版不影响样例。</div>
        </section>
      </div>
    </>
  );
}
