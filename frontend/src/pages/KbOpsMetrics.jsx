import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { CHART_H, Ring, Spark } from "../components/charts.jsx";
import { Loading } from "../components/common.jsx";
import { EmptyState, PageHeader } from "../components/kit.jsx";

// 六期 A142 知识运营 › 运营指标（#952 第一节 4）：入库、审核、复审、检索的运营计数，只数不判红绿（红绿只在健康总览）。
// 护栏抽检不通过率移到这里；专家抽检任务卡上线前没有数，写明何时有数。取数复用 /api/kb/stats，不加接口。
// #1188 D27：补齐总成 v2 7.2 所列——护栏抽检不通过率、依据层可用率、需求已定义率、专家一致率四格带走势，加到期环（总成 6.7 走查 T4 改名“到期：自动续期 N · 待复核 N”）。
// 依据层可用率、需求已定义率与健康总览同一份对账（/api/kb/health/overview 默认组合）；走势取每日快照各产品均值。
// #2456 B：专家一致率取 /api/kb/stats 的 expert_agreement（依据层家族 Agent 抽检与原审一致率，非依据层人工抽检另列）；到期续期取 /api/kb/stats 的 renew（读续期审计，只出计数）。
const SOURCE_LABEL = { public: "公开资料", expert: "专家萃取", project: "项目沉淀", internal: "内部制度改造" };

function Tile({ cap, value, sub }) {
  return (
    <div className="pnl pad g4">
      <div className="cap">{cap}</div>
      <div className="kpi-v">{value}</div>
      <div className="sub">{sub}</div>
    </div>
  );
}

const pct = (n, d) => (d ? `${Math.round((n / d) * 1000) / 10}%` : "—");
const per = (v) => (v == null ? "—" : `${v}%`);

// 快照点 → 某指标各产品均值序列（没有数的点跳过）
export function trendOf(ov, key) {
  return (ov?.trend_v33?.points || []).map((p) => {
    const xs = Object.values(p.products || {}).map((v) => v?.[key]).filter((v) => v != null);
    return xs.length ? Math.round(xs.reduce((a, b) => a + b, 0) / xs.length) : null;
  }).filter((v) => v != null);
}

function Metric({ cap, value, sub, values }) {
  return (
    <div className="pnl pad g4">
      <div className="cap">{cap}</div>
      <div className="kpi-v">{value}</div>
      {values?.length ? <Spark values={values} h={36} tier="card" label={`${cap}走势`} /> : null}
      <div className="sub">{sub}</div>
    </div>
  );
}

// #2456 B：依据层家族 Agent 抽检判通过即与原审（自动发布时判通过）一致；拿不准不计；经验 / 方法层人工抽检另列一行
function Agreement({ e }) {
  const b = e?.basis;
  const m = e?.manual;
  return (
    <section className="pnl pad g4" aria-label="专家一致率">
      <div className="cap">专家一致率（近 {e?.days ?? 30} 天）</div>
      <div className="kpi-v">{per(b?.rate)}</div>
      <div className="sub">{b?.checked
        ? <>依据层家族 Agent 抽检 {b.checked} 条，与原审一致 {b.agree} 条{b.unsure ? `（拿不准 ${b.unsure} 条不计）` : ""}</>
        : "暂无数据：依据层家族 Agent 抽检下了结论后在这里显示。"}</div>
      <div className="sub">经验 / 方法层人工抽检：{m?.checked ? `${per(m.rate)}（${m.agree} / ${m.checked} 条通过）` : "暂无"}</div>
    </section>
  );
}

function Renew({ r }) {
  if (!r) return null;
  const parts = [
    { label: "自动续期", value: r.renewed, color: "var(--cyan)" },
    { label: "待复核", value: r.flagged, color: "var(--amber)" },
  ];
  return (
    <section className="pnl pad" aria-label="到期复核">
      {/* #2189（60-v10 kopsk）：标题旁“看待复核”去审核台待复审（到期异常复核卡在那里办） */}
      <div className="sb"><h2 className="h2">到期：自动续期 {r.renewed} · 待复核 {r.flagged}</h2>
        <Link className="u-btn sm" to="/kb/card/version?tab=recheck">看待复核</Link></div>
      <div className="row mt6">
        <Ring parts={parts} size={CHART_H.main} center={r.handled ? `${r.renewed}/${r.handled}` : "0"} label="近 30 天到期处理构成" />
        <div className="sub">
          {r.handled ? (
            <>近 {r.days} 天到期 {r.handled} 条：Agent 比对近期签字改动与顾问反馈，无异常自动续期 <b>{r.renewed}</b>
              （程序规则 {r.by_rule} · Agent 判 {r.by_agent}，均记审计）· 有异常出复核卡 <b>{r.flagged}</b>（给知识专家“到期异常复核”卡）</>
          ) : <>近 {r.days} 天没有到期条目</>}
          <div>当前已到期待处理 {r.pending} 条（每天自动扫描）</div>
        </div>
      </div>
    </section>
  );
}

export default function KbOpsMetrics() {
  const [s, setS] = useState(null);
  const [ov, setOv] = useState(null);
  const [error, setError] = useState(null);
  const [reload, setReload] = useState(0);   // issue 1835 AC-fresh-03：运营指标取数出错可重试
  useEffect(() => {
    api.kbOpsMetrics().then(setS).catch(setError);
    api.kbHealthOverview().then(setOv).catch(() => setOv({}));   // 对账取不到只让两格显示“—”，不挡整页
  }, [reload]);
  if (!s) return <Loading error={error} what={error ? "运营指标" : ""} onRetry={() => { setError(null); setReload((n) => n + 1); }} />;
  const total = Object.values(s.by_source || {}).reduce((a, b) => a + b, 0);
  // #1960：后端 guard_spot 与自动发布暂停门禁同源（sample_stats），{ checked, failed, platform, agent }；无样本按暂无数据
  const guard = s.guard_spot?.checked ? s.guard_spot : null;
  return (
    <>
      <PageHeader cap="知识 · 运营" title="运营指标" desc="近 30 天的入库、审核与检索计数；能不能写看健康总览" />
      <div className="kpis" aria-label="运营指标">
        <Tile cap="近 30 天发布" value={s.published_30d} sub={`在库已发布 ${s.published} 条`} />
        <Tile cap="待审 / 草稿" value={`${s.in_review} / ${s.drafts}`} sub="需要认可的进我的任务" />
        <Tile cap="待复审" value={s.review_due_30d} sub={`已到期 ${s.review_due} 条 · 30 天内到期`} />
        <Tile cap="零命中检索" value={pct(s.zero_hit_searches_30d, s.searches_30d)} sub={`${s.zero_hit_searches_30d} / ${s.searches_30d} 次检索`} />
      </div>
      <div className="kpis mt12" aria-label="质量指标">
        <section className="pnl pad g4" aria-label="护栏抽检">
          <div className="cap">护栏抽检不通过率</div>
          {guard ? (
            <>
              <div className="kpi-v">{pct(guard.failed, guard.checked)}</div>
              <div className="sub">抽检 {guard.checked} 条，不通过 {guard.failed} 条</div>
              <div className="sub">平台核验 {guard.platform?.checked ?? 0} · Agent 审核 {guard.agent?.checked ?? 0}</div>
            </>
          ) : (
            <><div className="kpi-v">—</div><div className="sub">暂无数据：自动发布后的专家抽检开始派卡后在这里显示。</div></>
          )}
        </section>
        <Metric cap="依据层可用率" value={per(ov?.basis_rate)} values={trendOf(ov, "basis_rate")}
          sub="与健康总览同一口径（默认组合）" />
        <Metric cap="需求已定义率" value={per(ov?.defined_rate)} values={trendOf(ov, "defined_rate")}
          sub="已定义格 ÷ 全部格，与健康总览一致" />
        <Agreement e={s.expert_agreement} />
      </div>
      <Renew r={s.renew} />
      <section className="pnl pad" aria-label="来源构成">
        <h2 className="h2">来源构成</h2>
        {total === 0 ? <EmptyState title="暂无已发布条目">条目发布后按来源在这里统计。</EmptyState> : Object.entries(s.by_source).map(([k, n]) => (
          <div key={k} className="mt6">
            <div className="sb"><span>{SOURCE_LABEL[k] || k}</span><span className="mono">{n}</span></div>
            <div className="hbar"><i className="bg-c" style={{ "--w": (n / total) * 100 }} /></div>
          </div>
        ))}
        <div className="sub mt6">退役 {s.retired} 条</div>
      </section>
    </>
  );
}
