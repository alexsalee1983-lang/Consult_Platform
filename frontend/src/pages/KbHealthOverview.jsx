import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { hasRole, isKnowledge, useAuth } from "../auth.jsx";
import { api } from "../api.js";
import { canSee } from "../visibility.js";
import { LoadFail, Loading } from "../components/common.jsx";
import { EmptyState } from "../components/kit.jsx";
import Drawer from "../components/Drawer.jsx";
import RelLink from "../components/RelLink.jsx";
import { SampleEntry } from "../components/SampleView.jsx";
import { CHART_H, Radar, Ring } from "../components/charts.jsx";
import { MultiLine } from "../components/V10Charts.jsx";
import { BANNER_LINKS, CELL_STATES, FILL_LINKS, GAP_PATH, LAYERS, REASONS, SLOT_STATES, cellFraction, cellKey, cellReason, cellState, cellTitle, gapCellPath,
  parseCellKey, rateTone, reasonText, trendText, trendWindow, versionMarks } from "../kbHealth.js";

const SLOT_LT = { ok: "lt-ok", weak: "lt-y", missing: "lt-r" };
const TONE_LT = { ok: "lt-ok", amber: "lt-y", crim: "lt-r" };
// A191 一色一义：绿 = 达标，琥珀 = 勉强，红 = 不达标，灰 = 没有数据；需求已定义率是并列参考，用中性色
const TONE_COLOR = { ok: "var(--ok)", amber: "var(--amber)", crim: "var(--crim)" };
const TONE_BG = { ok: "bg-ok", amber: "bg-a", crim: "bg-r" };
const TONE_LIGHT = { ok: "ok", amber: "y", crim: "r" };

// 六期 A64（含 A98）健康总览（docs/知识健康口径v3.3.md 第四节，示意 design/screens/32 A～C）：
// 首屏一个数（可写率，按所选 产品 × 行业 × 地域，没选取默认组合，B78 口径 v3.4；旁附需求已定义率）+ 趋势（口径变更标记、预计日区间）+ 产品 × 12 域热力图 + 行业 / 地域 / 产品筛选；
// 红线指标异常才出横幅；点格子开右侧抽屉看卡在哪、要人做的、依据条款清单 n/m 与槽位明细、去补。
// 数据只取 B70 对账（/api/kb/health/overview、/cell），接口报错照实显示错误；A191（D-01）去掉示意数据与 ?demo=1 演示模式。
// A191（#1433，54-v4 health）：首屏三环（可写率、需求已定义率、依据层可用率）+ 30 天走势；热力图旁各域可写率雷达 + 逐产品可写率，
// 数字全取接口（domain_rates 由后端按格 可写章节 / 影响章节 给），页面不另算。
// 只放结果和人要做的事，Agent 与后台过程不上图；只说明知识能否支撑差距分析与整改建议。
// K3（#1228，54-v4 health）：依据层可用率（门槛 = 横幅线 95%）改为常驻指标，与可写率、需求已定义率并列；
// 补“缺口去向”块（与缺口与补齐同一份数据 /api/kb/gaps/board）：等人做 / 平台在补，只给能去处理的人看。
// #2073（#2010 负责人 12-23 按建议，严格按 v10）：v10 与总成都无“卡点”“要人做的”，从缺口去向与格子抽屉删。
const FILTER_KEYS = ["industry", "region", "product"];


const mmdd = (d) => (d || "").slice(5);

function Filters({ d, q, set }) {
  const f = d.filters || {};
  const def = f.default || {};
  const sel = (key, label, first, opts) => (
    <label className="sub">{label}{" "}
      <select className="sm" aria-label={label} value={q[key] || ""} onChange={(e) => set(key, e.target.value)}>
        <option value="">{first}</option>
        {(opts || []).map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    </label>
  );
  return (
    <div className="row g10 wrap" aria-label="筛选">
      {sel("industry", "行业", def.industry ? `默认 · ${def.industry}` : "默认", f.industries)}
      {sel("region", "地域", def.region ? `默认 · ${def.region}` : "默认", f.regions)}
      {sel("product", "产品", "全部", f.products)}
    </div>
  );
}

function Trend({ trend }) {
  const marks = versionMarks(trend?.points);
  if (!trend?.points?.length) return null;
  return (
    <div aria-label="趋势" className="kb-trend">
      {marks.map((m) => (
        <span key={m.date} title={m.note || undefined} style={{ "--x": m.at }}>
          <span className="mk" />
          <span className="sub mt">
            {mmdd(m.date)} 口径 {m.from}→{m.to}</span>
        </span>
      ))}
    </div>
  );
}

function RateRing({ name, rate, color, size }) {
  const v = rate ?? 0;
  const text = rate == null ? "—" : `${rate}%`;
  return <Ring size={size} label={`${name} ${text}`} center={text}
    parts={rate == null ? [] : [{ label: name, value: v, color }, { label: "余", value: 100 - v, color: "var(--s3)" }]} />;
}

// #2040 四态 · 域 × 层：格子详情 /api/kb/health/cell 的 layers = {层: writable / weak / blocked}（不进总览首屏，G12 字节预算）
const LAYER_STATE = { writable: "可写", weak: "勉强", blocked: "不能写" };
export const layerText = (m) => (m && Object.keys(m).length
  ? `按层：${Object.entries(m).map(([k, v]) => `${k}${LAYER_STATE[v] || v}`).join("、")}` : "");

// #2455（v10 health）：趋势、热力图下“结论：……”一句，只由同一份接口数据推出，不另取数
const pp = (n) => (n > 0 ? `+${n} 个百分点` : n < 0 ? `${n} 个百分点` : "持平");
export function trendConclusion(pts) {
  const r = (pts || []).filter((p) => p.rate != null);
  if (r.length < 2) return "";
  const dr = Math.round((r[r.length - 1].rate - r[0].rate) * 10) / 10;
  const def = r.filter((p) => p.defined_rate != null);
  const dd = def.length >= 2 ? Math.round((def[def.length - 1].defined_rate - def[0].defined_rate) * 10) / 10 : null;
  return `30 天可写率${dr ? " " : ""}${pp(dr)}${dd == null ? "" : `，需求已定义率${dd ? " " : ""}${pp(dd)}`}。`;
}

const HEAT_RANK = { blocked: 0, weak: 1 };
export function heatConclusion(d) {
  const n = { writable: 0, weak: 0, blocked: 0, undefined: 0 };
  let worst = null;
  for (const r of d?.cells || []) {
    for (const x of d.domains || []) {
      const counts = r.domains?.[x.key];
      const st = cellState(counts);
      n[st] += 1;
      if (st in HEAT_RANK && (!worst || HEAT_RANK[st] < HEAT_RANK[worst.st])) worst = { st, name: `${r.product} × ${x.name}`, why: cellReason(counts) };
    }
  }
  if (!n.writable && !n.weak && !n.blocked && !n.undefined) return "";
  const head = `可写 ${n.writable} 格 · 勉强 ${n.weak} 格 · 不能写 ${n.blocked} 格 · 未定义 ${n.undefined} 格`;
  return worst ? `${head}；先补“${worst.name}”（${CELL_STATES[worst.st].label}${worst.why ? ` · ${worst.why}` : ""}）。` : `${head}；已定义的格都可写。`;
}

// #2566 v10.2：30 天趋势改带日期轴的双线图（可写率 + 需求已定义率），下配一句结论
function Trend30({ trend }) {
  const pts = trendWindow(trend?.points);
  if (pts.length < 2) {
    // 点不够也留区块，写空态（字段由后端补：trend.points[{date, rate}] 至少 2 个）
    return <section aria-label="30 天走势" className="pnl pad"><h3 className="h2">30 天趋势</h3><div className="sub" data-ch="line">待后端补字段：趋势点不足 2 个</div></section>;   // data-ch 标图表槽位（issue 2584：版面门禁比版面不比数据）
  }
  const x = pts.map((p) => mmdd(p.date));
  const series = [{ label: "可写率", values: pts.map((p) => p.rate), color: "var(--ok)", cls: "lt-ok" }];
  if (pts.some((p) => p.defined_rate != null)) series.push({ label: "需求已定义率", values: pts.map((p) => p.defined_rate), color: "var(--cyan)", cls: "tx-c" });
  return (
    <section aria-label="30 天走势" className="pnl pad">
      <h3 className="h2">30 天趋势</h3>
      <MultiLine x={x} series={series} unit="%" h={180} label={`30 天可写率 ${pts.map((p) => p.rate).join("、")}`} />
      <div className="row sub g10 wrap">
        <span>{x[0]}</span><span className="f1" /><span>{x[x.length - 1]}</span>
      </div>
      <div className="row sub g10 wrap">
        {series.map((v) => <span key={v.label}><span className={v.cls}>■</span> {v.label}</span>)}
        {trend.eta && <span>预计达标 {trend.eta}</span>}
      </div>
      <div className="chartnote"><b>结论：</b>{trendConclusion(pts)}</div>
    </section>
  );
}

// #2566 v10.2：雷达加 30 天前虚线（domain_rates_base，后端有才画）与原因四类计数（按主热图格数）
const GRID_REASON = { none: "没有", missing: "没有", stale: "过时", untrusted: "不可信", notfound: "找不到", unfound: "找不到" };
export function gridReasonCounts(grid) {
  const n = { 没有: 0, 过时: 0, 不可信: 0, 找不到: 0 };
  for (const r of grid || []) for (const c of Object.values(r.layers || {})) for (const [k, v] of Object.entries(c.reasons || {})) if (GRID_REASON[k]) n[GRID_REASON[k]] += v;
  return n;
}
function DomainRadar({ d }) {
  const head = d.combo?.product;
  const row = d.cells.find((r) => r.product === head) || d.cells[0];
  if (!row?.domain_rates) return <section className="pnl pad" aria-label="各域可写率"><h3 className="h2">各域可写率</h3><div className="sub">还没有可算的域</div></section>;
  const base = row.domain_rates_base;
  const items = d.domains.map((x) => {
    const v = row.domain_rates[x.key];
    return { axis: x.name, score: v ?? 0, base: base?.[x.key], light: v == null ? "g" : TONE_LIGHT[rateTone(v)], why: v == null ? "需求未定义" : `${v}%` };
  });
  const why = gridReasonCounts(d.grid);
  return (
    <section className="pnl pad" aria-label="各域可写率">
      <h3 className="h2">各域可写率</h3> <span className="sub">{row.product} · 红虚线 = {d.trend?.target ?? 70}% 验收线 · 灰点 = 需求未定义</span>
      <div className="row jcc">
        <Radar items={items} size={CHART_H.main} pad={50} warn={d.trend?.target ?? 70} label={`${row.product} 各域可写率`} />
      </div>
      <div className="chartnote">{base ? "虚线为 30 天前。" : ""}原因四类：{Object.entries(why).map(([k, v]) => `${k} ${v}`).join(" · ")}。</div>
    </section>
  );
}

// #2566 v10.2 主热图：所选组合下 12 域 × 4 层四态（grid，H.2），点格进缺口与补齐该格；顾问、项目经理只看状态
const GRID_STATE = { writable: "writable", weak: "weak", blocked: "blocked", grey: "undefined" };
export function gridConclusion(d) {
  const n = { writable: 0, weak: 0, blocked: 0, undefined: 0 };
  const name = Object.fromEntries((d?.domains || []).map((x) => [x.key, x.name]));
  let worst = null;
  for (const r of d?.grid || []) for (const l of d.grid_layers || []) {
    const c = r.layers?.[l] || {};
    const st = GRID_STATE[c.status] || "undefined";
    n[st] += 1;
    if (st in HEAT_RANK && (!worst || HEAT_RANK[st] < HEAT_RANK[worst.st])) {
      const k = Object.keys(c.reasons || {}).find((x) => GRID_REASON[x]);
      worst = { st, name: `${name[r.domain] || r.domain} · ${l}`, why: k ? GRID_REASON[k] : "" };
    }
  }
  if (!(n.writable + n.weak + n.blocked + n.undefined)) return "";
  const head = `可写 ${n.writable} 格 · 勉强 ${n.weak} 格 · 不能写 ${n.blocked} 格 · 未定义 ${n.undefined} 格`;
  return worst ? `${head}；先补“${worst.name}”（${CELL_STATES[worst.st].label}${worst.why ? ` · ${worst.why}` : ""}）。` : `${head}；已定义的格都可写。`;
}
function GridHeat({ d, fullView, onCell }) {
  const name = Object.fromEntries(d.domains.map((x) => [x.key, x.name]));
  const lays = d.grid_layers || [];
  if (!d.grid?.length) return <div className="sub" data-ch="heat">待后端补字段：所选组合的域 × 层格子（grid）</div>;
  return (
    <div className="tbl-wrap">
      <table className="hm" aria-label="域 × 层热力图" data-ch="heat">
        <thead><tr><th />{lays.map((l) => <th key={l}>{l}</th>)}</tr></thead>
        <tbody>
          {d.grid.map((r) => (
            <tr key={r.domain}>
              <th className="hm-p">{name[r.domain] || r.domain}</th>
              {lays.map((l) => {
                const c = r.layers?.[l] || {};
                const s = GRID_STATE[c.status] || "undefined";
                const title = `${name[r.domain] || r.domain} · ${l}`;
                if (s === "undefined") return <td key={l}><div className="hc hc-n" title={`${title}：需求未定义`} /></td>;
                const cs = CELL_STATES[s];
                const k = Object.keys(c.reasons || {}).find((x) => GRID_REASON[x]);
                const why = s === "writable" || !k ? "" : GRID_REASON[k];
                return (
                  <td key={l}>
                    <button type="button" className={`hc ${cs.cls}${why ? " hc-w" : ""}`} aria-label={`${title} ${cs.label}`}
                      title={`${title}：${cs.label}${why ? ` · 主要原因：${why}` : ""}${fullView ? "" : " · 只看状态"}`} onClick={() => onCell(r.domain)}>
                      <span className="hc-s">{cs.short}</span>{why && <span className="hc-rs">{why}</span>}
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// #2566 v10.2“先补这几格”：与缺口列表同一数据源、同一排序（后端 focus）；只列要人做或等投料，Agent 在补只计数
export function focusImpact(r) {
  return `${r.blocking ? "阻塞交付 · " : ""}解锁 ${r.chapters ?? 0} 章 · ${r.projects ?? 0} 个项目要用`;
}
function FocusTable({ f, d, fullView }) {
  const name = Object.fromEntries(d.domains.map((x) => [x.key, x.name]));
  const c = f?.counts || {};
  const rows = f?.rows || [];
  return (
    <section className="pnl pad" aria-label="先补这几格">
      <div className="sb wrap g8"><h3 className="h2">先补这几格</h3>
        <span className="sub">按影响排序 · 等人做 {c.person ?? 0} · 平台在补 {c.agent ?? 0} · 等投料 {c.feed ?? 0}</span>
        {fullView && <RelLink to={GAP_PATH}>看补齐方案</RelLink>}</div>
      {/* issue 2584：没 focus 或没行时表头照样在（同演示版面），空态写在表里 */}
      <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>格</th><th>状态</th><th>影响</th><th>卡在</th><th /></tr></thead>
          <tbody>
            {!f && <tr><td colSpan={5} className="sub">待后端补字段：先补这几格（focus）</td></tr>}
            {f && !rows.length && <tr><td colSpan={5} className="sub">没有要人做或等投料的格。Agent 正在补的只计数，不逐条列。</td></tr>}
            {rows.map((r, i) => {
              const dom = (r.cell || "").split(":").pop();
              return (
                <tr key={r.gap_id}>
                  <td>{name[dom] || dom} · {r.layer}</td>
                  <td><span className={`legend ${r.state === "不能写" ? "hc-r" : r.state === "勉强" ? "hc-o" : "hc-n"}`}>{r.state}</span></td>
                  <td>{focusImpact(r)}{r.overdue && <b className="lt-r"> · 逾期</b>}</td>
                  <td>{r.wait_key === "feed" ? "等投料（任何人）" : `${r.who}${r.fix || ""}`}{r.need_by ? ` · ${mmdd(r.need_by)}` : ""}</td>
                  <td>{fullView && <Link className={`u-btn sm${i ? "" : " pri"}`} to={`${GAP_PATH}?hl=${r.gap_id}`}>去处理</Link>}</td>
                </tr>
              );
            })}
          </tbody>
        </table></div>
      <div className="chartnote">只列要人做或等投料的格；Agent 正在补的只计数，不逐条列。</div>
    </section>
  );
}

function ProductBars({ cells }) {
  return (
    <section className="pnl pad" aria-label="逐产品可写率">
      <h3 className="h2">逐产品可写率</h3>
      <div data-ch="hbar">{cells.map((r) => (
        <div key={r.product} className="mt8">
          <div className="sb"><span>{r.product}</span><span className="mono">{r.rate == null ? "—" : `${r.rate}%`}</span></div>
          <div className="hbar">{r.rate != null && <i className={TONE_BG[rateTone(r.rate)]} style={{ "--w": r.rate }} />}</div>
        </div>
      ))}</div>
    </section>
  );
}

// 54-v4 F11/F12：项目经理、顾问点格只看状态与受影响章节——不出批次、要人做的、条款与槽位明细，也没有任何去补或缺口链接
function CellBrief({ title, c, onClose }) {
  if (!c) return <Drawer title={title} onClose={onClose}><Loading /></Drawer>;
  const st = CELL_STATES[c.state] || CELL_STATES.undefined;
  return (
    <Drawer title={title} onClose={onClose}>
      <div><span className={`legend ${st.cls}`}>{st.label}</span> <span className="sub">（{c.scope}）</span></div>
      <div className="sub">受影响章节：{c.chapters?.length ? c.chapters.join("、") : "无"}</div>
      {layerText(c.layers) && <div className="sub">{layerText(c.layers)}</div>}
    </Drawer>
  );
}

function CellDrawer({ title, c, onClose, fill }) {
  if (!c) return <Drawer title={title} onClose={onClose}><Loading /></Drawer>;
  const st = CELL_STATES[c.state] || CELL_STATES.undefined;
  const reasons = reasonText(c.reasons);
  const basis = c.basis;
  const lack = basis ? basis.items.filter((x) => x.state !== "ok") : [];
  const upcoming = lack.filter((x) => x.effective);
  const layerCount = (layer) => {
    const s = (c.slots || []).filter((x) => x.layer === layer);
    return s.length ? `${LAYERS[layer]} ${s.filter((x) => x.state === "ok").length}/${s.length}` : null;
  };
  const slotSum = ["method", "practice", "sample", "industry"].map(layerCount).filter(Boolean).join(" · ");
  return (
    <Drawer title={title} onClose={onClose}>
      <div>
        <span className={`legend ${st.cls}`}>{st.label}</span> <span className="sub">（{c.scope}）</span>
        {c.chapters?.length > 0 && <span className="sub"> · 影响 {c.chapters.join("、")}</span>}
      </div>
      {(c.needed_by || reasons) && <div className="sub">{c.needed_by}{c.needed_by && reasons ? " · " : ""}{reasons && `原因：${reasons}`}</div>}
      {(c.other_scopes || []).map((o) => (
        <div key={o.scope} className="sub">{o.scope}：{(CELL_STATES[o.state] || CELL_STATES.undefined).label}{o.note ? `（${o.note}）` : ""}</div>
      ))}
      {c.note && <div className="sub">{c.note}</div>}
      {layerText(c.layers) && <div className="sub">{layerText(c.layers)}</div>}
      {c.platform_filling && <div className="sub tx-c">平台在补 {c.platform_filling.count} 项，预计 {c.platform_filling.eta} 前完成，不用管</div>}
      {basis && (
        <details>
          <summary className="sub">依据条款清单 {basis.have}/{basis.need}
            {basis.need > basis.have && `（缺 ${basis.need - basis.have} 条${upcoming.length ? `，${upcoming.length} 条 ${upcoming[0].effective} 生效` : ""}）`}</summary>
          <ul className="lst" aria-label="依据条款清单">
            {basis.items.map((x) => {
              const [label] = SLOT_STATES[x.state] || SLOT_STATES.missing;
              const lt = SLOT_LT[x.state] || "lt-r";
              return <li key={x.clause} className="sb"><span>{x.clause}</span>
                <span className={`sub ${lt}`}>{label}{x.state !== "ok" && x.reason ? ` · ${REASONS[x.reason] || x.reason}` : ""}{x.effective ? ` · ${x.effective} 生效` : ""}</span></li>;
            })}
          </ul>
        </details>
      )}
      {(c.slots || []).length > 0 && (
        <details>
          <summary className="sub">槽位明细（{slotSum}）</summary>
          <ul className="lst" aria-label="槽位明细">
            {c.slots.map((x) => {
              const [label] = SLOT_STATES[x.state] || SLOT_STATES.missing;
              const lt = SLOT_LT[x.state] || "lt-r";
              return <li key={`${x.layer}-${x.title}`} className="sb"><span><span className="sub">{LAYERS[x.layer] || x.layer}</span> {x.title}</span>
                <span className={`sub ${lt}`}>{label}{x.state !== "ok" && x.reason ? ` · ${REASONS[x.reason] || x.reason}` : ""}</span></li>;
            })}
          </ul>
        </details>
      )}
      {fill && (c.fill || []).length > 0 && (
        <div className="row g6" aria-label="去补">
          <span className="sub">去补：</span>
          {c.fill.map((k) => FILL_LINKS[k] && <Link key={k} className="u-btn sm" to={FILL_LINKS[k].to}>{FILL_LINKS[k].label}</Link>)}
        </div>
      )}
    </Drawer>
  );
}

// 六期 B57：月度试写校准只给一行入口（上次校准日期 · 偏差格数 · 待审建议），待审卡在“我的任务”给业务负责人
export function TrialLine({ t }) {
  if (!t) return null;
  const last = t.last;
  const th = t.threshold ?? 5;
  const rate = last ? last.rate ?? (last.judged ? Math.round((last.deviated * 1000) / last.judged) / 10 : null) : null;
  return (
    <div className="sub" aria-label="试写校准">
      {/* #2455 v10：“每月试写校准偏差 x%（阈值 5%）”，阈值取后端 reconcile.trial.warn_rate */}
      上次校准：{last ? `${last.date} · ${rate == null ? "" : `偏差 ${rate}%（阈值 ${th}%）${rate > th ? "· 超过阈值" : ""} · `}`
        + `${rate == null ? "偏差 " : ""}${last.deviated}/${last.judged} 格` : "尚未校准"}
      {t.pending > 0 ? <> · <RelLink to="/my-tasks">待审建议 {t.pending} 项</RelLink></> : " · 无待审建议"}
    </div>
  );
}

// 六期 A91（54-v4 F11/F12）：去补、去处理链接（采集、投料箱、找专家）只给知识专家、知识管理员与业务负责人；
// 顾问、项目经理从项目行点开只看格子状态抽屉，不出缺口处理入口。
// 六期 O8（总成 v3.5 6.9 第 3 条）：产品视图选能力视角时，同一份槽位再按能力项展开一行（底数只算一次，视角是投影）；
// 格子口径、颜色、原因角标同上面热力图；能力项只用于差距分析的组织方式，不代表测评或认证判定。
function CapView({ v }) {
  const n = v.nodes.filter((x) => cellState(x.counts) !== "undefined").length;
  return (
    <section className="pnl pad" aria-label={`${v.product} 能力视角`}>
      <div className="cap">{v.product} 按{v.view_kind}视角展开 · {v.nodes.length} 个能力项（已定义 {n} 个）— 同一份槽位换分组</div>
      {v.nodes.length ? (
        <div className="tbl-wrap">
          <table className="hm" aria-label={`${v.product} 能力视角热力图`} data-ch="heat">
            <thead><tr>{v.nodes.map((x) => <th key={x.key} title={x.ref ? `SOC-CMM ${x.ref}` : "公司自设"}>{x.name}</th>)}</tr></thead>
            <tbody>
              <tr>
                {v.nodes.map((x) => {
                  const s = cellState(x.counts);
                  if (s === "undefined") return <td key={x.key}><div className="hc hc-n" title={`${v.product} × ${x.name}：需求未定义`} /></td>;
                  const cs = CELL_STATES[s];
                  const f = cellFraction(x.counts);
                  const why = s === "writable" ? "" : cellReason(x.counts);
                  return (
                    <td key={x.key}>
                      <div className={`hc ${cs.cls}${why ? " hc-w" : ""}`} aria-label={`${v.product} × ${x.name} ${cs.label}`}
                        title={`${cellTitle(v.product, x.name, x.counts)}${why ? ` · 主要原因：${why}` : ""}`}>
                        <b>{f.ok}/{f.all}</b><span className="hc-s">{cs.short}</span>{why && <span className="hc-rs">{why}</span>}
                      </div>
                    </td>
                  );
                })}
              </tr>
            </tbody>
          </table>
        </div>
      ) : <EmptyState title="能力视角还没有能力项">能力视角目录维护后这里按能力项展开；先看上面的统一控制域热力图。</EmptyState>}
    </section>
  );
}

// issue 1837（附录 F.2，AC-kpano-04 同款）：还没有产品可算时的“看示例（BANK-A）”——纯前端静态虚拟数据，只读、不调后端、不进计数
const SAMPLE_HEAT = [["SOC", "可写 3/3", "勉强 1/2 · 不可信", "不能写 0/2 · 没有"], ["DSG", "可写 2/2", "可写 1/1", "勉强 2/3 · 过时"]];
function SampleHeat() {
  return (
    <div className="tbl-wrap">
      <table className="tbl" aria-label="示例热力图">
        <thead><tr><th>产品</th>{["治理与战略", "安全监测与运营", "数据安全"].map((x) => <th key={x}>{x}</th>)}</tr></thead>
        <tbody>{SAMPLE_HEAT.map(([p, ...cs]) => <tr key={p}><th>{p}</th>{cs.map((c, i) => <td key={i}>{c}</td>)}</tr>)}</tbody>
      </table>
    </div>
  );
}

export default function KbHealthOverview({ fill = false }) {
  const [params, setParams] = useSearchParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  // 知识管理员、业务负责人、知识专家（km/ld/ex）点格跳缺口与补齐；其余（项目经理、顾问）只看简要抽屉
  const fullView = isKnowledge(user) || hasRole(user, "project_lead");
  const q = Object.fromEntries(FILTER_KEYS.filter((k) => params.get(k)).map((k) => [k, params.get(k)]));
  const qKey = JSON.stringify(q);
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [reload, setReload] = useState(0);   // issue 1835 AC-health-03：对账接口出错可重试
  const [cell, setCell] = useState(null);
  const [trial, setTrial] = useState(null);
  const [sideFail, setSideFail] = useState({});
  const [retry, setRetry] = useState(0);   // issue 1426（BS06）：试写校准取数失败显示“没取到”，不当成“没有”
  const sel = parseCellKey(params.get("cell"));
  const selKey = sel ? cellKey(...sel) : "";

  // A191 perf：试写校准与对账同一时刻发出，不串在对账之后
  useEffect(() => {
    // 六期 A170：健康总览对全体业务角色只读；试写校准只给能去处理的人取，顾问不再白吃一次 403
    // #2566 v10.2：“缺口去向”块由“先补这几格”（overview.focus，同一数据源）取代，不再另取缺口看板
    if (!fill) return;
    api.kbTrialCalibration().then((v) => { setTrial(v); setSideFail((o) => ({ ...o, trial: false })); }, () => { setTrial(null); setSideFail((o) => ({ ...o, trial: true })); });
  }, [fill, retry]);
  useEffect(() => {
    api.kbHealthOverview(JSON.parse(qKey)).then(setD).catch(setError);
  }, [qKey, reload]);
  useEffect(() => {
    setCell(null);
    if (!selKey) return;
    const [product, domain] = parseCellKey(selKey);
    api.kbHealthCell({ ...JSON.parse(qKey), product, domain }).then(setCell).catch(setError);
  }, [selKey, qKey]);

  const update = useCallback((k, v) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    setParams(next, { replace: true });
  }, [params, setParams]);

  if (!d) return <Loading error={error} what={error ? "健康总览" : ""} onRetry={() => { setError(null); setReload((n) => n + 1); }} />;
  const domName = Object.fromEntries(d.domains.map((x) => [x.key, x.name]));
  const undefinedCells = d.cells.reduce((n, r) => n + d.domains.filter((x) => cellState(r.domains[x.key]) === "undefined").length, 0);
  const a = d.applied || {};
  const tone = rateTone(d.writable_rate);
  const combo = d.combo || {};

  const basisT = d.basis_target ?? 95;
  const basisOk = d.basis_rate != null && d.basis_rate >= basisT;
  // 主热图点格：按所选组合的产品 × 该域（知识角色跳缺口与补齐该格，顾问、项目经理开简要抽屉）
  const onGrid = (dom) => {
    const key = cellKey(combo.product || d.cells[0]?.product || "", dom);
    if (fullView) navigate(gapCellPath(params, key)); else update("cell", key);
  };

  return (
    <>
      {/* #2590 AC-v102-12：依据层横幅的“去处理”去知识运营（来源与采集），只给能进知识运营的知识管理员，知识专家只看横幅 */}
      {(d.banners || []).map((b) => (
        <div key={b.kind} role="alert" className="pnl pad row alert-r">
          <span>⚠ {b.text}</span>{fill && (b.kind !== "basis_rate" || canSee(user, "kbOps")) && (b.to || BANNER_LINKS[b.kind]) && <RelLink to={b.to || BANNER_LINKS[b.kind]}>去处理</RelLink>}
        </div>
      ))}
      <section className="pnl pad" aria-label="健康总览">
        <div className="sb wrap g8">
          <Filters d={d} q={q} set={update} />
          {/* #2224 总成 6.2：默认组合由业务负责人在 规则与阈值 › 知识规则 设定，其他角色只读 */}
          {hasRole(user, "project_lead") && <RelLink to="/settings/rules?tab=kb">设定默认组合</RelLink>}
        </div>
        <div className="sub">可写率（{[combo.product, combo.industry, combo.region].filter(Boolean).join(" × ")}{combo.is_default ? "，默认组合" : ""}）</div>
        <div className="row g12 ai-b wrap" aria-label="可写率">
          <span className={`kpi-v ${TONE_LT[tone] || ""}`}>
            {d.writable_rate == null ? "—" : `${d.writable_rate}%`}</span>
          <span className="tx2">{trendText(d.trend)}</span>
          <span className="sub sep-l">需求已定义 {d.defined_rate == null ? "—" : `${d.defined_rate}%`}</span>
          <span className="sub sep-l" aria-label="依据层可用率">依据层可用率{" "}
            <b className={d.basis_rate == null ? undefined : basisOk ? "lt-ok" : "lt-r"}>
              {d.basis_rate == null ? "—" : `${d.basis_rate}%`}</b> · 门槛 {basisT}%</span>
        </div>
        <Trend trend={d.trend} />
      </section>
      {/* #2566 v10.2 第一行“环 | 趋势”（c-1-2） */}
      <div className="ch-pair c-1-2">
        <section className="pnl pad" aria-label="三环">
          <div className="row g14 wrap jcc" data-ch="rings">
            <RateRing name="可写率" rate={d.writable_rate} color={TONE_COLOR[tone] || "var(--tx3)"} size={CHART_H.card} />
            <RateRing name="需求已定义率" rate={d.defined_rate} color="var(--cyan)" size={CHART_H.card} />
            <RateRing name="依据层可用率" rate={d.basis_rate} color={basisOk ? "var(--ok)" : "var(--crim)"} size={CHART_H.card} />
          </div>
          <div className="row sub g10 wrap">
            <span>可写率 {d.writable_rate == null ? "—" : `${d.writable_rate}%`}</span>
            <span>需求已定义率 {d.defined_rate == null ? "—" : `${d.defined_rate}%`}（并列看，防少定义刷高）</span>
            <span title={`依据层是发布门槛，低于 ${basisT}% 顶部出红线横幅`}>依据层可用率 {d.basis_rate == null ? "—" : `${d.basis_rate}%`}（门槛 {basisT}%）</span>
            {d.trend?.fill_month != null && <span>本月已补齐 {d.trend.fill_month} 个缺口</span>}
          </div>
        </section>
        <Trend30 trend={d.trend} />
      </div>
      {!d.cells.length && (
        <EmptyState title="还没有产品可算可写率" action={<SampleEntry what="健康总览"><SampleHeat /></SampleEntry>}>
          这页看知识能不能支撑写稿：产品的章节槽位定义好、条目入库后，按控制域 × 层出热力图。
        </EmptyState>
      )}
      {/* 第二行“热力 | 雷达”：主热图 = 所选组合下 12 域 × 4 层 */}
      <div className="ch-pair">
        <section className="pnl pad" aria-label="热力图">
          <h3 className="h2">四态 · 域 × 层</h3>
          <GridHeat d={d} fullView={fullView} onCell={onGrid} />
          <div className="row sub g10 wrap" aria-label="图例">
            <span className="legend hc-g">可写</span>
            <span className="legend hc-o">勉强</span>
            <span className="legend hc-r hc-x">不能写</span>
            <span className="legend hc-n">未定义</span>
            <span>· 角标 = 原因（没有 / 过时 / 不可信 / 找不到）</span>
          </div>
          {d.grid?.length > 0 && <div className="chartnote"><b>结论：</b>{gridConclusion(d)}{fullView ? "" : " 点格只看状态和受影响章节。"}</div>}
        </section>
        <DomainRadar d={d} />
      </div>
      <FocusTable f={d.focus} d={d} fullView={fullView} />
      {/* “按产品 × 域看”：保留平台的产品 × 域表，作第二张表默认折叠，标题写对 */}
      <details className="pnl pad" aria-label="按产品 × 域看">
        <summary className="sb wrap g8"><h3 className="h2">按产品 × 域看</h3><span className="sub">平台保留 · 默认收起</span></summary>
        <div className="tbl-wrap">
          <table className="hm" aria-label="知识健康热力图" data-ch="heat">
            <thead><tr><th />{d.domains.map((x) => <th key={x.key}>{x.name}</th>)}</tr></thead>
            <tbody>
              {d.cells.map((r) => (
                <tr key={r.product}>
                  <th className="hm-p">{r.product}{r.rate != null && <div className="sub">可写率 {r.rate}%</div>}</th>
                  {d.domains.map((x) => {
                    const counts = r.domains[x.key];
                    const s = cellState(counts);
                    const cs = CELL_STATES[s];
                    if (s === "undefined") return <td key={x.key}><div className="hc hc-n" title={`${r.product} × ${x.name}：需求未定义`} /></td>;
                    const on = selKey === cellKey(r.product, x.key);
                    const f = cellFraction(counts);
                    const why = s === "writable" ? "" : cellReason(counts);
                    return (
                      <td key={x.key}>
                        <button type="button" className={`hc ${cs.cls}${why ? " hc-w" : ""}${on ? " sel" : ""}`} aria-pressed={on}
                          aria-label={`${r.product} × ${x.name} ${cs.label}`}
                          title={`${cellTitle(r.product, x.name, counts)}${why ? ` · 主要原因：${why}` : ""}`}
                          onClick={() => (fullView ? navigate(gapCellPath(params, cellKey(r.product, x.key)))
                            : update("cell", cellKey(r.product, x.key)))}>
                          <b>{f.ok}/{f.all}</b><span className="hc-s">{cs.short}</span>{why && <span className="hc-rs">{why}</span>}
                        </button>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="row sub g10 wrap">
          <span>未定义 {undefinedCells} 格 · 大字 = 可写章节 / 影响章节；格内不打分，百分比只在行头与顶部汇总</span>
          <span>· 当前筛选：{a.industry || "默认"} · {a.region || "默认"} · {a.product || "全部"}</span>
        </div>
        {d.cells.length > 0 && <div className="chartnote"><b>结论：</b>{heatConclusion(d)}</div>}
      </details>
      {d.views?.map((v) => <CapView key={v.product} v={v} />)}
      <ProductBars cells={d.cells} />
      <div className="sub" aria-label="图下注">规则 <span className="mono">{d.rules_version}</span>{d.updated_at ? ` · 快照 ${d.updated_at}` : ""} ·
        可写率只算知识这一侧，客户资料未到的在项目页单列；只说明知识能否支撑差距分析与整改建议。</div>
      <TrialLine t={trial} />
      {sideFail.trial && <LoadFail what="试写校准" onRetry={() => setRetry((n) => n + 1)} />}
      {sel && (fullView ? <CellDrawer title={`${sel[0]} × ${domName[sel[1]] || sel[1]}`} c={cell} fill={fill} onClose={() => update("cell", "")} />
        : <CellBrief title={`${sel[0]} × ${domName[sel[1]] || sel[1]}`} c={cell} onClose={() => update("cell", "")} />)}
    </>
  );
}
