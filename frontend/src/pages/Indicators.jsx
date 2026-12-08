import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { Legend, Ring, Spark } from "../components/charts.jsx";
import { autoShares, byKey, naList, northConclusion, redLights } from "../indicatorsBoard.js";
import { PageHeader } from "../components/kit.jsx";

// 指标看板（三期 F2① 起；六期 A143 改成一屏经营盘，示意 54）：北极星累计线、三条红线灯、质量 / 效率 / 知识 / 自动化四格，
// v4.0 验收口径、自动化验收、卡片统计、每项口径收进默认收起的“验收与口径”。
// 只有数字和口径，不含项目代号和内容；只给咨询业务负责人。指标仍按时间窗现算。
const STATUS = {
  ok: { label: "达标", cls: "c-g" },
  breach: { label: "越红线", cls: "c-r" },
  trend: { label: "看趋势", cls: "c-c" },
  na: { label: "暂无数据", cls: "c-n" },
};
const WINDOWS = [[7, "近 7 天"], [30, "近 30 天"], [90, "近 90 天"]];
const DETAIL = {
  signed: "签署", deliverables: "交付件", eval: "评测", questions: "评测题", edits: "改稿次数",
  all_sections: "全部章节平均", published: "发布", auto: "自动发布", human_reviews_per_100: "人工审核次数 / 百条",
  human_reviews: "人工审核次数",
};

const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v * 1000) / 10}%`);

// 四期 F2③：v4.0 验收口径（萃取跳过率、四格分列），口径见 backend/app/services/indicators_v4.py
function V4({ v4 }) {
  const s = v4.extraction_skip;
  const st = STATUS[s.status] || STATUS.na;
  return (
    <section className="pnl pad" aria-label="v4.0 验收口径">
      <h2 className="h2">v4.0 验收口径</h2>
      <div className="sub">
        经验萃取跳过率 <span className="mono">{pct(s.value)}</span>（已答 {s.answered}、跳过 {s.skipped}，阈值 30%）{" "}
        <span className={`chip ${st.cls}`}>{s.status === "breach" ? "超阈值" : st.label}</span>
      </div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>产品·行业</th><th>签署</th><th>编造条款号</th><th>发布</th><th>自动发布率</th></tr></thead>
        <tbody>
          {v4.grids.map((g) => (
            <tr key={g.key}>
              <td>{g.key}</td>
              <td className="mono">{g.signed}</td>
              <td className={`mono ${g.fabricated_clauses ? "c-r" : ""}`}>{g.fabricated_clauses}</td>
              <td className="mono">{g.published}</td>
              <td className="mono">{pct(g.auto_publish_rate)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </div>
      <div className="sub">编造条款号只算签署交付件，对比评测的编造条号在上表总数里；通用条目会同时算进多个格子。各格可写率见知识健康（B70 对账）。</div>
    </section>
  );
}

// 四期 F5：自动化验收三条与自适应抽检，口径见 backend/app/services/automation_ledger.py
const SPOT = { tight: "收紧（退回人工）", normal: "常规", relaxed: "放开" };
function Automation({ a }) {
  const rows = [
    [a.soc_manual, a.soc_manual.value ?? "—", `≤ ${a.soc_manual.threshold} 次（SOC 项目 ${a.soc_manual.projects} 个，取最多）`],
    [a.fact_auto, pct(a.fact_auto.value), `≥ ${pct(a.fact_auto.threshold)}（自动 ${a.fact_auto.auto}、人工 ${a.fact_auto.manual}）`],
    [a.spot_error, pct(a.spot_error.value), `≤ ${pct(a.spot_error.threshold)}（抽检 ${a.spot_error.checks} 条）`],
    [a.daily_manual, a.daily_manual.value ?? "—", `≤ ${a.daily_manual.threshold} 件`],
  ];
  return (
    <section className="pnl pad" aria-label="自动化验收">
      <h2 className="h2">自动化验收</h2>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>指标</th><th>当前</th><th>目标</th><th>状态</th></tr></thead>
        <tbody>
          {rows.map(([m, v, goal]) => {
            const st = STATUS[m.status] || STATUS.na;
            return (
              <tr key={m.label}>
                <td>{m.label}</td>
                <td className="mono">{v}</td>
                <td className="sub">{goal}</td>
                <td><span className={`chip ${st.cls}`}>{st.label}</span></td>
              </tr>
            );
          })}
        </tbody>
      </table>
      </div>
      <div className="sub">
        事实抽检比例 <span className="mono">{pct(a.spot.rate)}</span>：{SPOT[a.spot.state] || a.spot.state}（连续通过 {a.spot.streak} 条）。
        发现差错即每条都抽，连续通过 20 条恢复常规，连续 100 条无差错减半。
      </div>
    </section>
  );
}

// 五期 A65：卡片统计，与全景“卡在谁”同一口径（backend/app/project/card_model.py）
export function CardStats({ rows }) {
  return (
    <section className="pnl pad" aria-label="卡片统计">
      <h2 className="h2">卡片统计</h2>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>类型</th><th>待处理</th><th>其中卡门禁</th><th>已处理</th><th>推翻推荐</th><th>自动确认</th><th>抽检</th><th>抽检不通过</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.type}>
              <td>{r.type}</td>
              {["open", "gate_open", "resolved", "overridden", "auto", "spot_checked", "spot_failed"].map((k) => <td key={k} className="mono">{r[k]}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
      </div>
    </section>
  );
}

function show(m) {
  if (m.value === null || m.value === undefined) return "—";
  if (m.unit === "比例") return `${Math.round(m.value * 1000) / 10}%`;
  return `${m.value} ${m.unit}`;
}

// 口径说明：原来的整张指标表，收进“验收与口径”
function Basis({ metrics }) {
  return (
    <section className="pnl pad" aria-label="每项指标口径">
      <h2 className="h2">每项指标口径</h2>
      <table className="tbl">
        <thead>
          <tr><th>类</th><th>指标</th><th>数值</th><th>目标</th><th>状态</th><th>口径与说明</th></tr>
        </thead>
        <tbody>
          {metrics.map((m) => {
            const s = STATUS[m.status] || STATUS.trend;
            const extra = Object.entries(m.detail || {}).map(([k, v]) => `${DETAIL[k] || k} ${v}`).join(" · ");
            return (
              <tr key={m.key}>
                <td className="sub">{m.category}</td>
                <td>{m.name}</td>
                <td className="mono">{show(m)}</td>
                <td className="sub">{m.target}</td>
                <td><span className={`chip ${s.cls}`}>{s.label}</span></td>
                <td className="sub">{m.basis}{m.note && `。${m.note}`}{extra && <div className="mono">{extra}</div>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </section>
  );
}

const card = { display: "flex", flexDirection: "column", gap: 6, minWidth: 0 };
const LIGHT = { ok: "var(--ok)", bad: "var(--crim)", na: "var(--tx3)" };

function North({ m, prev, days, series }) {
  return (
    <section className="pnl pad" style={card} aria-label="北极星">
      <div><b>北极星 · 合格交付件数</b> <span className="sub">— 签署、门禁一次通过、来源全部核对得上、无编造条款号</span></div>
      <div style={{ display: "flex", gap: 16, alignItems: "center" }}>
        <div style={{ minWidth: 110 }}>
          <b className="mono" style={{ fontSize: 40, lineHeight: 1, display: "block" }}>{m?.value ?? 0}</b>
          <span className="sub">近 {days} 天累计 · 上一窗口 {prev}</span>
        </div>
        <div style={{ flex: 1, minWidth: 0 }}><Spark values={series?.qualified_cum || []} w={560} h={90} label="合格交付件累计线" /></div>
      </div>
      <div className="sub" style={{ color: "var(--tx2)" }}>{northConclusion(m?.value ?? 0, prev, days)}</div>
    </section>
  );
}

function Lights({ lights }) {
  return (
    <section className="pnl pad" style={card} aria-label="三条红线">
      <b>三条红线</b>
      {lights.map((l) => {
        const body = (
          <>
            <i style={{ width: 12, height: 12, borderRadius: "50%", flex: "none", background: LIGHT[l.tone],
              boxShadow: l.tone === "na" ? "none" : `0 0 8px ${LIGHT[l.tone]}` }} />
            <div>
              <b style={{ display: "block", color: l.tone === "bad" ? "var(--crim)" : "var(--tx)" }}>{l.title}</b>
              <span className="sub">{l.sub}</span>
            </div>
          </>
        );
        const st = { display: "flex", gap: 10, alignItems: "center", padding: "8px 4px", borderBottom: "1px solid var(--ln)" };
        return l.to
          ? <Link key={l.key} to={l.to} data-light={l.tone} style={{ ...st, textDecoration: "none" }}>{body}</Link>
          : <div key={l.key} data-light={l.tone} style={st}>{body}</div>;
      })}
    </section>
  );
}

function Big({ children, extra }) {
  return (
    <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
      <b className="mono" style={{ fontSize: 26 }}>{children}</b>{extra}
    </div>
  );
}

function Quad({ m, series, ledger, spot, health }) {
  const shares = autoShares(ledger);
  const runs = m.agent_runs;
  const human = m.human_minutes_per_100?.detail?.human_reviews_per_100;
  const mini = (label, v) => (
    <div style={{ background: "var(--s2)", borderRadius: 6, padding: "6px 8px" }}>
      <b className="mono" style={{ display: "block", fontSize: 16 }}>{v}</b><span className="sub">{label}</span>
    </div>
  );
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 12 }}>
      <section className="pnl pad" style={card} aria-label="质量">
        <b>质量 · 门禁一次通过率</b>
        <Big>{show(m.gate_first_pass || {})}</Big>
        <Spark values={series?.first_pass || []} h={70} label="门禁一次通过率分段" />
        <div className="sub" style={{ borderTop: "1px solid var(--ln)", paddingTop: 6 }}>
          建议类章节改稿幅度 <b className="mono">{show(m.advice_edit_magnitude || {})}</b>
        </div>
      </section>
      <section className="pnl pad" style={card} aria-label="效率">
        <b>效率 · 初稿时长（中位数）</b>
        <Big>{show(m.draft_hours || {})}</Big>
        <Spark values={series?.draft_hours || []} h={70} label="初稿时长分段" />
        <div className="sub">证据齐到初稿齐的日历小时，含 Agent 自动起草</div>
      </section>
      <section className="pnl pad" style={card} aria-label="知识">
        <b>知识 · 可写率</b>
        <Big extra={<Link className="sub" to="/kb/health" style={{ color: "var(--cyan)" }}>看健康总览 →</Link>}>
          {health?.recent_writable_rate == null ? "—" : `${health.recent_writable_rate}%`}
        </Big>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(3, 1fr)", gap: 6 }}>
          {mini("有效引用", show(m.effective_citations || {}))}
          {mini("自动发布率", show(m.auto_publish_rate || {}))}
          {mini("人工审核 / 百条", human ?? "—")}
        </div>
        <div className="sub">只放一个数，红绿与分格看健康总览。</div>
      </section>
      <section className="pnl pad" style={card} aria-label="自动化">
        <b>自动化 · 谁在做</b>
        {shares.length ? (
          <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
            <Ring parts={shares} label="自动、人工、抽检占比" />
            <Legend parts={shares} />
          </div>
        ) : <div className="sub">窗内没有自动或人工处理记录</div>}
        <div className="sub">
          {spot && <>事实抽检：{SPOT[spot.state] || spot.state}，连续通过 {spot.streak} 条 · </>}
          后台运行失败 <span className={`mono ${runs?.value ? "c-r" : ""}`}>{runs?.value ?? 0}</span> 次
        </div>
      </section>
    </div>
  );
}

export default function Indicators() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [incidents, setIncidents] = useState([]);
  const [health, setHealth] = useState(null);
  useEffect(() => {
    setData(null);
    setError(null);
    api.indicators(days).then(setData).catch((e) => setError(e.message));
  }, [days]);
  useEffect(() => {      // 泄漏灯链到质量事件；可写率与健康总览首屏同一个数（B70，54-v4 P18），取不到只显示“—”
    api.qualityIncidents("open").then((r) => setIncidents(r.items || [])).catch(() => setIncidents([]));
    api.kbHealthOverview().then(setHealth).catch(() => setHealth(null));
  }, []);
  const m = byKey(data?.metrics);
  const na = data ? naList(data.metrics) : [];
  return (
    <div className="col g12">
      <PageHeader cap="咨询业务负责人 · 仅负责人" title="指标看板" />
      <div style={{ display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap" }}>
        <div className="tabs" role="tablist" aria-label="时间窗">
          {WINDOWS.map(([d, label]) => (
            <button key={d} type="button" role="tab" aria-selected={d === days} className={d === days ? "on" : undefined}
              onClick={() => setDays(d)}>{label}</button>
          ))}
        </div>
        <span className="sub">按时间窗现算，只有数字和口径，不含项目代号和内容</span>
      </div>
      {error && <div className="err" role="alert">{error}</div>}
      {!data && !error && <Loading />}
      {data && (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1.7fr) minmax(0, 1fr)", gap: 12 }}>
            <North m={m.qualified_deliverables} prev={data.prev_qualified ?? 0} days={days} series={data.series} />
            <Lights lights={redLights(data.metrics, incidents)} />
          </div>
          <Quad m={m} series={data.series} ledger={data.ledger} spot={data.automation?.spot} health={health} />
          {na.length > 0 && (
            <div className="sub" style={{ border: "1px dashed var(--ln2)", borderRadius: 8, padding: "8px 12px" }}>
              暂无数据 {na.length} 项：{na.join(" · ")}
            </div>
          )}
          <details className="pnl pad">
            <summary style={{ cursor: "pointer", color: "var(--tx2)" }}>
              验收与口径：v4.0 验收口径 · 自动化验收与自适应抽检 · 卡片统计 · 每项指标口径说明
            </summary>
            <div style={{ display: "flex", flexDirection: "column", gap: 12, marginTop: 12 }}>
              {data.v4 && <V4 v4={data.v4} />}
              {data.automation && <Automation a={data.automation} />}
              {data.cards && <CardStats rows={data.cards} />}
              <Basis metrics={data.metrics} />
            </div>
          </details>
        </>
      )}
    </div>
  );
}
