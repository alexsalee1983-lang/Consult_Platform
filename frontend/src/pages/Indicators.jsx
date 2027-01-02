import { fmtNum } from "../fmt.js";
import { useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { Legend, Ring, Spark } from "../components/charts.jsx";
import { autoShares, byKey, naList, northConclusion, redLights } from "../indicatorsBoard.js";
import { PageHeader } from "../components/kit.jsx";
import RelLink from "../components/RelLink.jsx";

// 指标看板（三期 F2① 起；六期 A143 改成一屏经营盘，示意 54）：北极星累计线、三条红线灯、质量 / 效率 / 知识 / 自动化四格，
// 知识八项（A131）；v4.0 验收口径、自动化验收、卡片统计、每项口径收进默认收起的“验收与口径”。
// 只有数字和口径，不含项目代号和内容；只给业务负责人。指标仍按时间窗现算。
const STATUS = {
  ok: { label: "达标", cls: "c-g" },
  breach: { label: "越红线", cls: "c-r" },
  trend: { label: "看趋势", cls: "c-c" },
  na: { label: "暂无数据", cls: "c-n" },
};
const WINDOWS = [[7, "7 天"], [30, "30 天"], [90, "90 天"]];   // #2037：60-v10 metrics 页头 u-seg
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
        <span className={`u-chip ${st.cls}`}>{s.status === "breach" ? "超阈值" : st.label}</span>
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
      <div className="sub">编造条款号只算签署交付件，对比评测的编造条号在上表总数里；通用条目会同时算进多个格子。各格可写率见知识健康。</div>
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
                <td><span className={`u-chip ${st.cls}`}>{st.label}</span></td>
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

// 六期 A175（54-v4 X25）：季度评审一页，口径见 backend/app/services/quarter_review.py
function QSpark({ vals }) {
  const pts = vals.map((v, i) => [i, v]).filter(([, v]) => v !== null && v !== undefined);
  if (pts.length < 2) return null;
  const ys = pts.map(([, v]) => v);
  const lo = Math.min(...ys);
  const span = Math.max(...ys) - lo || 1;
  const xy = pts.map(([i, v]) => `${i * 30 + 2},${20 - ((v - lo) / span) * 16}`).join(" ");
  return <svg width="64" height="22" aria-hidden="true"><polyline points={xy} fill="none" stroke="var(--cyan)" strokeWidth="1.5" /></svg>;
}

export function QuarterReview({ q, onArchive }) {
  const fmt = (v, unit) => (v === null || v === undefined ? "—" : `${v}${unit}`);
  return (
    <section className="pnl pad" id="quarter" aria-label="季度评审">
      <div className="row">
        <h2 className="h2">季度评审 · 知识与交付效率（{q.label}）</h2>
        <span className="f1" />
        {q.archived ? <span className="u-chip c-g">已存档</span>
          : <button className="u-btn sm" onClick={onArchive}>存档</button>}
      </div>
      <div className="tbl-wrap">
        <table className="tbl">
          <thead>
            <tr><th>指标</th>{q.quarters.map((x) => <th key={x.start}>{x.label}</th>)}<th>走势</th><th>口径</th></tr>
          </thead>
          <tbody>
            {q.metrics.map((m) => (
              <tr key={m.key}>
                <td>{m.name}</td>
                {q.quarters.map((x) => <td key={x.start} className="mono">{fmt(x[m.key], m.unit)}</td>)}
                <td><QSpark vals={q.quarters.map((x) => x[m.key])} /></td>
                <td className="sub">{m.basis}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="sub">{q.note}。结论由负责人写进季度评审记录，平台存档只记季度和四个数字。</div>
    </section>
  );
}

function show(m) {
  if (m.value === null || m.value === undefined) return "—";
  if (m.unit === "比例") return `${Math.round(m.value * 1000) / 10}%`;
  return `${m.value} ${m.unit}`;
}

// 六期 F8（#1537）：同业对标。数只来自知识库已发布的行业参考条目（公开报告要点，经知识审核发布），没有就不出数
export function Peer({ rows, metrics }) {
  const m = byKey(metrics);
  const list = (rows || []).filter((r) => m[r.key]);
  return (
    <section className="pnl pad" aria-label="同业对标">
      <h2 className="h2">同业对标</h2>
      {list.length === 0 ? (
        <div className="sub">暂无公开对标：知识库里还没有已发布的行业参考对标数</div>
      ) : (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>指标</th><th>本平台</th><th>公开对标</th><th>出处</th></tr></thead>
            <tbody>
              {list.map((r) => (
                <tr key={`${r.key}-${r.doc_id}`} data-k={r.key}>
                  <td>{m[r.key].name}</td>
                  <td className="mono">{show(m[r.key])}</td>
                  <td className="mono">{show({ ...m[r.key], value: r.value })}</td>
                  <td className="sub">{r.title} · <span className="mono">{r.doc_id}</span>（{r.note}）</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

// 口径说明：原来的整张指标表，收进“验收与口径”
function Basis({ metrics }) {
  return (
    <section className="pnl pad" aria-label="每项指标口径">
      <h2 className="h2">每项指标口径</h2>
      <div className="tbl-wrap">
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
                <td><span className={`u-chip ${s.cls}`}>{s.label}</span></td>
                <td className="sub">{m.basis}{m.note && `。${m.note}`}{extra && <div className="mono">{extra}</div>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
      </div>
    </section>
  );
}


function North({ m, prev, days, series }) {
  return (
    <section className="pnl pad ind-card" aria-label="北极星">
      <div><b>北极星 · 合格交付件数</b> <span className="sub">— 签署、门禁一次通过、来源全部核对得上、无编造条款号</span></div>
      <div className="row g14">
        <div className="ind-north">
          <b className="mono ind-big">{m?.value ?? 0}</b>
          <span className="sub">近 {days} 天累计 · 上一窗口 {prev}</span>
        </div>
        <div className="f1 mw0"><Spark values={series?.qualified_cum || []} w={560} h={90} tier="main" label="合格交付件累计线" /></div>
      </div>
      <div className="sub tx2">{northConclusion(m?.value ?? 0, prev, days)}</div>
    </section>
  );
}

function Lights({ lights, label = "三条红线" }) {
  return (
    <section className="pnl pad ind-card" aria-label={label}>
      <h3 className="h2">{label}</h3>
      {lights.map((l) => {
        const body = (
          <>
            <i />
            <div>
              <b>{l.title}</b>
              <span className="sub">{l.sub}</span>
            </div>
          </>
        );
        return l.to
          ? <Link key={l.key} to={l.to} data-light={l.tone} className="light">{body}</Link>
          : <div key={l.key} data-light={l.tone} className="light">{body}</div>;
      })}
    </section>
  );
}

// #2037（60-v10 metrics）：质量事件 P1～P3 未关闭数，去质量事件页处理
function QualityEvents({ items }) {
  const n = (lv) => (items || []).filter((i) => i.level === lv).length;
  return (
    <section className="pnl pad ind-card" aria-label="质量事件">
      <div className="sb"><h3 className="h2">质量事件</h3><RelLink to="/quality-incidents">质量事件</RelLink></div>
      <div className="row g12">
        {["P1", "P2", "P3"].map((lv) => <span key={lv}><b className="kpi-v">{n(lv)}</b> <span className="sub">{lv}</span></span>)}
      </div>
    </section>
  );
}

function Big({ children, extra }) {
  return (
    <div className="row g10">
      <b className="mono ind-mid">{children}</b>{extra}
    </div>
  );
}

// issue 2621（v10.2 metrics g3 第一格）：知识 · 可写率，从原四格拆出
function KnowledgeCard({ m, health }) {
  const human = m.human_minutes_per_100?.detail?.human_reviews_per_100;
  const mini = (label, v) => (
    <div className="ind-mini">
      <b className="mono">{v}</b><span className="sub">{label}</span>
    </div>
  );
  return (
    <section className="pnl pad ind-card" aria-label="知识">
      <b>知识 · 可写率</b>
      <Big extra={<RelLink to="/kb/health">看健康总览</RelLink>}>
        {per(health?.writable_rate_all)}
      </Big>
      <div className="ind-minis">
        {mini("有效引用", show(m.effective_citations || {}))}
        {mini("自动发布率", show(m.auto_publish_rate || {}))}
        {mini("人工审核 / 百条", human ?? "—")}
      </div>
      <div className="sub">只放一个数，红绿与分格看健康总览。</div>
    </section>
  );
}

// issue 2621（v10.2 metrics 三条红线）：客户数据不出项目区 / 模型只经网关 / 资质边界；数据取后端 red_lines，没返回时写“待后端补字段”
export const RED_LINES_V102 = [
  { key: "isolation", title: "客户数据不出项目区", parts: [["越权访问", "unauthorized"], ["404 拦截", "not_found_blocked"]], bad: "unauthorized" },
  { key: "gateway", title: "模型只经网关", parts: [["旁路调用", "gateway_bypass"]], bad: "gateway_bypass" },
  { key: "boundary", title: "资质边界", parts: [["禁用结论用语命中", "forbidden_terms"]], bad: "forbidden_terms" },
];
export function redLinesV102(r) {
  return RED_LINES_V102.map((l) => {
    const has = r && l.parts.every(([, k]) => r[k] != null);
    return { key: l.key, title: l.title, tone: !has ? "na" : r[l.bad] > 0 ? "bad" : "ok",
      sub: has ? l.parts.map(([n, k]) => `${n} ${r[k]}`).join(" · ") : "待后端补字段" };
  });
}

// issue 2621（v10.2 metrics g3 第二格）：交付 · 关口按期率 / 一次签回率 / 回流按时率，取后端 delivery（百分数）
export const DELIVERY_ROWS = [["关口按期率", "gate_on_time", "var(--ok)"], ["一次签回率", "first_sign_back", "var(--cyan)"], ["回流按时率", "reflow_on_time", "var(--cyan)"]];
export function DeliveryCard({ d }) {
  return (
    <section className="pnl pad ind-card" aria-label="交付">
      <h3 className="h2">交付</h3>
      {d ? (
        <svg viewBox="0 0 300 96" role="img" aria-label="交付三项比率" width="100%">
          {DELIVERY_ROWS.map(([n, k, c], i) => {
            const v = d[k];
            const y = i * 32;
            return (
              <g key={k} data-k={k}>
                <text x="0" y={y + 15} fill="var(--tx2)" fontSize="12">{n}</text>
                <rect x="84" y={y + 4} width="180" height="14" rx="3" fill="var(--s2)" />
                {v != null && <rect x="84" y={y + 4} width={Math.max(0, Math.min(100, v)) * 1.8} height="14" rx="3" fill={c} />}
                <text x="300" y={y + 15} fill="var(--tx)" fontSize="12" textAnchor="end">{v == null ? "—" : `${v}%`}</text>
              </g>
            );
          })}
        </svg>
      ) : <div className="sub">待后端补字段</div>}
    </section>
  );
}

function Quad({ m, series, ledger, spot }) {
  const shares = autoShares(ledger);
  const runs = m.agent_runs;
  return (
    <div className="ind-quad">
      <section className="pnl pad ind-card" aria-label="质量">
        <b>质量 · 门禁一次通过率</b>
        <Big>{show(m.gate_first_pass || {})}</Big>
        <Spark values={series?.first_pass || []} h={70} tier="card" label="门禁一次通过率分段" />
        <div className="sub ind-sep">
          建议类章节改稿幅度 <b className="mono">{show(m.advice_edit_magnitude || {})}</b>
        </div>
      </section>
      <section className="pnl pad ind-card" aria-label="效率">
        <b>效率 · 初稿时长（中位数）</b>
        <Big>{show(m.draft_hours || {})}</Big>
        <Spark values={series?.draft_hours || []} h={70} tier="card" label="初稿时长分段" />
        <div className="sub">证据齐到初稿齐的日历小时，含 Agent 自动起草</div>
      </section>
      <section className="pnl pad ind-card" aria-label="自动化">
        <b>自动化 · 谁在做</b>
        {shares.length ? (
          <div className="row g12">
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

const per = (v) => (v == null ? "—" : `${v}%`);   // 后端已是百分数
const num = (v, unit) => (v == null ? "—" : `${v} ${unit}`);

// 六期 A131：知识格八项（知识健康口径 v3.3 第四节，示意 54-v4 运行与审计 › 指标看板 · 知识）。
// 可写率（全产品）、依据层可用率、需求已定义率与健康总览同一份对账；依据层低于阈值（总览出横幅）才标红，其余不判红绿。
function KbEight({ health, cal, kb }) {
  const basisBad = (health?.banners || []).some((b) => b.kind === "basis_rate");
  const tiles = [
    ["writable", "可写率（全产品）", per(health?.writable_rate_all)],
    ["basis", "依据层可用率", per(health?.basis_rate), basisBad],
    ["defined", "需求已定义率", per(health?.defined_rate)],
    ["calibration", "签字校准一致率", per(cal?.rate), false, cal?.judged ? `已判 ${cal.judged} 章` : ""],
    ["sign_edit", "签字前修改率", per(kb?.sign_edit_rate)],
    ["feedback", "顾问“不对 / 过时”", num(kb?.feedback_flags, "条")],
    ["zero_hit", "零命中提议", num(kb?.zero_hit_proposals, "张"), false, "待产品专家处理"],
    ["expert", "专家一致率", per(kb?.expert_agreement), false, kb?.expert_agreement == null ? "暂无抽检" : "依据层家族 Agent 抽检"],
  ];
  return (
    <section className="pnl pad ind-card" aria-label="知识八项">
      <div className="sb">
        <b>知识 · 八项</b>
        <RelLink to="/kb/health">看健康总览</RelLink>
      </div>
      <div className="ind-k8">
        {tiles.map(([k, label, v, bad, note]) => (
          <div key={k} data-k={k} data-tone={bad ? "bad" : undefined} className="ind-mini">
            <span className="sub">{label}</span>
            <b className="mono">{v}</b>
            {note && <span className="sub">{note}</span>}
          </div>
        ))}
      </div>
    </section>
  );
}

// 六期 A221（总成 v3.2 7.3，v7 演示）：Agent 运行结果 · 近 7 天，只看结果；平台管理不设 Agent 页签。
// 口径见 backend/app/services/indicators.py agent_results：网关调用按 Agent 计，成功率低于 98.5% 标琥珀。
const AG_WARN = 0.985;
const secs = (v) => (v == null ? "—" : `${v} 秒`);
export function AgentResults({ r }) {
  const rows = r?.rows || [];
  const low = (x) => x.success_rate != null && x.success_rate < AG_WARN;
  return (
    <section className="pnl pad" aria-label="Agent 运行结果">
      <div className="sb"><h2 className="h2">Agent 运行结果 · 近 {r?.days ?? 7} 天</h2>
        <span className="sub">只看结果；失败或卡住照常推卡，不在业务页面显示 Agent</span></div>
      <div className="ind-top ind-ag mt12">
        <div>
          <svg className="ag-bars" viewBox={`0 0 460 ${rows.length * 30}`} role="img" aria-label="各 Agent 成功率">
            {rows.map((x, i) => (
              <g key={x.code} transform={`translate(0 ${i * 30})`}>
                <text x="0" y="19" fill="var(--tx2)" fontSize="12">{x.name}</text>
                <rect x="120" y="10" width="280" height="10" rx="2" fill="var(--s3)" />
                <rect className="ag-bar" x="120" y="10" width={280 * (x.success_rate ?? 0)} height="10" rx="2"
                  fill={low(x) ? "var(--amber)" : "var(--ok)"} />
                <text x="408" y="19" fill={low(x) ? "var(--amber)" : "var(--tx2)"} fontSize="12">{pct(x.success_rate)}</text>
              </g>
            ))}
          </svg>
          <div className="sub mt6">成功率低于 98.5% 标琥珀；失败已自动重试并计入质量事件，无需处理。</div>
        </div>
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>Agent</th><th>运行</th><th>成功率</th><th>平均耗时</th><th>异常</th></tr></thead>
            <tbody>
              {rows.map((x) => (
                <tr key={x.code}>
                  <td>{x.name}</td>
                  <td className="mono">{fmtNum(x.runs)}</td>
                  <td className={`mono${low(x) ? " tx-a" : ""}`}>{pct(x.success_rate)}</td>
                  <td className="mono">{secs(x.avg_seconds)}</td>
                  <td className="mono">{x.anomalies}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}

// 六期 F.11 续（#1844，总成 F.11 第 2、3 条）：v3.5 成功指标块——只按项目、产品聚合，不出个人排名；
// 达标标绿、未达标标红，没有数据不判；判断数据开关（JUDGMENT_CAPTURE）关时对应格写“未开启采集”。口径见 backend/app/services/success_metrics.py
const fmtS = (v, unit) => (v == null ? "—" : unit === "比例" ? pct(v) : `${v} ${unit}`);
export function Success({ s }) {
  return (
    <section className="pnl pad ind-card" aria-label="v3.5 成功指标">
      <div className="sb"><b>v3.5 成功指标</b>
        <span className="sub">只按项目、产品聚合，不出个人排名{s.projects ? ` · ${s.projects} 个项目` : ""}</span></div>
      <div className="ind-k8">
        {s.metrics.map((m) => (
          <div key={m.key} data-k={m.key} className="ind-mini"
            data-tone={m.met === true ? "ok" : m.met === false ? "bad" : undefined}>
            <span className="sub">{m.name}</span>
            <b className="mono">{fmtS(m.value, m.unit)}</b>
            <span className="sub">目标 {m.direction === "le" ? "≤" : m.target === 1 ? "" : "≥"}{fmtS(m.target, m.unit)}</span>
            {m.note && <span className="sub">{m.note}</span>}
            {m.by_product.map((r) => <span key={r.product} className="sub">{r.product} {fmtS(r.value, m.unit)}</span>)}
          </div>
        ))}
      </div>
    </section>
  );
}

// 六期 A251 + F.11（#1844）：速度块——各页交互慢于阈值次数与“进入到主动作完成”平均用时（前端上报，自进程启动起）；
// Agent 建议采纳率（采纳 / 改后采纳 / 不采纳）与返工（同一对象 7 天内再改或被退回）按时间窗。
const ms = (v) => (v == null ? "—" : v >= 1000 ? `${Math.round(v / 100) / 10} 秒` : `${v} 毫秒`);
export function Speed({ sp }) {
  const pages = sp.pages || [];
  const ad = sp.adoption || { rows: [] };
  return (
    <section className="pnl pad" aria-label="速度">
      <div className="sb"><h2 className="h2">速度</h2>
        <span className="sub">交互 {fmtNum(sp.total ?? 0)} 次 · 慢于 {sp.threshold_ms}ms {fmtNum(sp.slow ?? 0)} 次</span></div>
      <div className="ind-top mt12">
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>页面</th><th>交互</th><th>慢于 {sp.threshold_ms}ms</th><th>主动作平均用时</th></tr></thead>
            <tbody>
              {pages.map((p) => (
                <tr key={p.route}>
                  <td className="mono">{p.route}</td>
                  <td className="mono">{fmtNum(p.total)}</td>
                  <td className={`mono${p.slow ? " tx-a" : ""}`}>{fmtNum(p.slow)}</td>
                  <td className="mono">{ms(p.main_avg_ms)}</td>
                </tr>
              ))}
              {!pages.length && <tr><td colSpan={4} className="sub">还没有上报</td></tr>}
            </tbody>
          </table>
        </div>
        <div className="col g12">
          <div className="tbl-wrap">
            <table className="tbl" aria-label="Agent 建议采纳率">
              <thead><tr><th>Agent 建议</th><th>采纳</th><th>改后采纳</th><th>不采纳</th><th>采纳率</th></tr></thead>
              <tbody>
                {ad.rows.map((r) => (
                  <tr key={r.kind}>
                    <td>{r.label}</td><td className="mono">{r.adopted}</td><td className="mono">{r.edited}</td>
                    <td className="mono">{r.rejected}</td><td className="mono">{pct(r.rate)}</td>
                  </tr>
                ))}
                {!ad.rows.length && <tr><td colSpan={5} className="sub">{ad.note || "窗内暂无数据"}</td></tr>}
              </tbody>
            </table>
          </div>
          <div className="sub">
            返工（{sp.rework?.days ?? 7} 天内）：{(sp.rework?.rows || []).map((r) => `${r.label} ${r.count} 次`).join(" · ") || "—"}
          </div>
        </div>
      </div>
    </section>
  );
}

export default function Indicators() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [quarter, setQuarter] = useState(null);
  useEffect(() => { api.quarterReview().then(setQuarter).catch(() => setQuarter(null)); }, []);
  const archive = () => api.archiveQuarter().then(() => setQuarter((q) => ({ ...q, archived: true })))
    .catch((e) => setError(e.message));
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
      <PageHeader cap="系统 · 业务负责人" title="指标看板" desc="一屏经营盘">
        <span className="u-seg" role="group" aria-label="时间窗">
          {WINDOWS.map(([d, label]) => (
            <button key={d} type="button" aria-pressed={d === days} className={d === days ? "on" : undefined}
              onClick={() => setDays(d)}>{label}</button>
          ))}
        </span>
      </PageHeader>
      <div className="sub">近 {days} 天 · 按时间窗现算，只有数字和口径，不含项目代号和内容</div>
      {error && <div className="err" role="alert">{error}</div>}
      {!data && !error && <Loading />}
      {data && (
        <>
          <div className="ind-top">
            <North m={m.qualified_deliverables} prev={data.prev_qualified ?? 0} days={days} series={data.series} />
            <Lights lights={redLinesV102(data.red_lines)} />
          </div>
          <div className="ind-quad" aria-label="知识 交付 质量事件">
            <KnowledgeCard m={m} health={health} />
            <DeliveryCard d={data.delivery} />
            <QualityEvents items={incidents} />
          </div>
          {data.agent_results && <AgentResults r={data.agent_results} />}
          <details className="pnl pad">
            <summary className="ind-sum">
              验收与口径：v4.0 验收口径 · 自动化验收与自适应抽检 · 卡片统计 · 每项指标口径说明
            </summary>
            <div className="col g12 mt12">
              {data.v4 && <V4 v4={data.v4} />}
              {data.automation && <Automation a={data.automation} />}
              {data.cards && <CardStats rows={data.cards} />}
              <Basis metrics={data.metrics} />
            </div>
          </details>
          {/* issue 2621：v10.2 一屏经营盘不含以下块；都是实际指标，折叠保留，由统筹写回设计 */}
          <details className="pnl pad" aria-label="更多指标">
            <summary className="ind-sum">更多指标：原红线口径 · 质量 · 效率 · 自动化 · 知识八项 · 同业对标 · 成功指标 · 速度</summary>
            <div className="col g12 mt12">
              <Lights lights={redLights(data.metrics, incidents)} label="原红线口径" />
              <Quad m={m} series={data.series} ledger={data.ledger} spot={data.automation?.spot} />
              <KbEight health={health} cal={data.sign_calibration} kb={data.kb_board} />
              <Peer rows={data.peer_benchmark} metrics={data.metrics} />
              {data.success && <Success s={data.success} />}
              {data.speed && <Speed sp={data.speed} />}
              {na.length > 0 && (
                <div className="sub ind-na">
                  暂无数据 {na.length} 项：{na.join(" · ")}
                </div>
              )}
            </div>
          </details>
        </>
      )}
      {quarter && <QuarterReview q={quarter} onArchive={archive} />}
    </div>
  );
}
