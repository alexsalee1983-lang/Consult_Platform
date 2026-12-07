import { useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { PageHeader } from "../components/kit.jsx";

// 六期 A142 知识运营 › 运营指标（#952 第一节 4）：入库、审核、复审、检索的运营计数，只数不判红绿（红绿只在健康总览）。
// 护栏抽检不通过率移到这里；专家抽检任务卡上线前没有数，写明何时有数。取数复用 /api/kb/stats，不加接口。
const SOURCE_LABEL = { public: "公开资料", expert: "专家萃取", project: "项目沉淀", internal: "内部制度改造" };

function Tile({ cap, value, sub }) {
  return (
    <div className="pnl pad" style={{ gap: 4 }}>
      <div className="cap">{cap}</div>
      <div className="kpi-v">{value}</div>
      <div className="sub">{sub}</div>
    </div>
  );
}

const pct = (n, d) => (d ? `${Math.round((n / d) * 1000) / 10}%` : "—");

export default function KbOpsMetrics() {
  const [s, setS] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => { api.kbStats().then(setS).catch(setError); }, []);
  if (!s) return <Loading error={error} />;
  const total = Object.values(s.by_source || {}).reduce((a, b) => a + b, 0);
  const guard = s.guard_spot;   // 专家抽检上线后由后端给出 { checked, failed }
  return (
    <>
      <PageHeader cap="知识 · 运营" title="运营指标" desc="近 30 天的入库、审核与检索计数；能不能写看健康总览" />
      <div className="kpis" aria-label="运营指标">
        <Tile cap="近 30 天发布" value={s.published_30d} sub={`在库已发布 ${s.published} 条`} />
        <Tile cap="待审 / 草稿" value={`${s.in_review} / ${s.drafts}`} sub="需要认可的进我的任务" />
        <Tile cap="待复审" value={s.review_due_30d} sub={`已到期 ${s.review_due} 条 · 30 天内到期`} />
        <Tile cap="零命中检索" value={pct(s.zero_hit_searches_30d, s.searches_30d)} sub={`${s.zero_hit_searches_30d} / ${s.searches_30d} 次检索`} />
      </div>
      <section className="pnl pad" aria-label="护栏抽检">
        <h2 className="h2">护栏抽检不通过率</h2>
        {guard ? (
          <div className="sub"><span className="mono">{pct(guard.failed, guard.checked)}</span>（抽检 {guard.checked} 条，不通过 {guard.failed} 条）</div>
        ) : (
          <div className="sub">暂无数据：自动发布后的专家抽检开始派卡后在这里显示。</div>
        )}
      </section>
      <section className="pnl pad" aria-label="来源构成">
        <h2 className="h2">来源构成</h2>
        {total === 0 ? <div className="sub">暂无已发布条目</div> : Object.entries(s.by_source).map(([k, n]) => (
          <div key={k} style={{ marginTop: 6 }}>
            <div className="sb"><span>{SOURCE_LABEL[k] || k}</span><span className="mono">{n}</span></div>
            <div className="hbar"><i style={{ width: `${(n / total) * 100}%`, background: "var(--cyan)" }} /></div>
          </div>
        ))}
        <div className="sub" style={{ marginTop: 6 }}>退役 {s.retired} 条</div>
      </section>
    </>
  );
}
