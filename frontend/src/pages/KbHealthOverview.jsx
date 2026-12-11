import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { hasRole, isKnowledge, useAuth } from "../auth.jsx";
import { api } from "../api.js";
import { Loading } from "../components/common.jsx";
import { EmptyState } from "../components/kit.jsx";
import Drawer from "../components/Drawer.jsx";
import RelLink from "../components/RelLink.jsx";
import { BANNER_LINKS, CELL_STATES, FILL_LINKS, LAYERS, REASONS, SLOT_STATES, cellFraction, cellKey, cellReason, cellState, cellTitle, gapCellPath, mockCell, mockOverview,
  parseCellKey, rateTone, reasonText, trendText, versionMarks } from "../kbHealth.js";

// 六期 A64（含 A98）健康总览（docs/知识健康口径v3.3.md 第四节，示意 design/screens/32 A～C）：
// 首屏一个数（可写率，按所选 产品 × 行业 × 地域，没选取默认组合，B78 口径 v3.4；旁附需求已定义率）+ 趋势（口径变更标记、预计日区间）+ 产品 × 12 域热力图 + 行业 / 地域 / 产品筛选；
// 红线指标异常才出横幅；点格子开右侧抽屉看卡在哪、要人做的、依据条款清单 n/m 与槽位明细、去补。
// 数据只取 B70 对账（/api/kb/health/overview、/cell），接口报错照实显示错误；示意数据只在演示模式（?demo=1）用并标明。
// 只放结果和人要做的事，Agent 与后台过程不上图；只说明知识能否支撑差距分析与整改建议。
// K3（#1228，54-v4 health）：依据层可用率（门槛 = 横幅线 95%）改为常驻指标，与可写率、需求已定义率并列；
// 补“缺口去向”块（与缺口与补齐同一份数据 /api/kb/gaps/board）：等人做 / 平台在补 + 卡点前 3，只给能去处理的人看。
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
    <div aria-label="趋势" style={{ position: "relative", height: 22, width: "min(420px, 100%)", margin: "4px 0 8px",
      borderBottom: "1.5px solid var(--cyan)", background: "linear-gradient(90deg, transparent, var(--cyan-d))" }}>
      {marks.map((m) => (
        <span key={m.date} title={m.note || undefined}>
          <span style={{ position: "absolute", left: `${m.at * 100}%`, top: -4, bottom: -4, borderLeft: "1.5px dashed var(--tx3)" }} />
          <span className="sub" style={{ position: "absolute", left: `calc(${m.at * 100}% + 4px)`, top: 2, color: "var(--tx3)", whiteSpace: "nowrap" }}>
            {mmdd(m.date)} 口径 {m.from}→{m.to}</span>
        </span>
      ))}
    </div>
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
    </Drawer>
  );
}

function CellDrawer({ title, c, onClose, fill }) {
  if (!c) return <Drawer title={title} onClose={onClose}><Loading /></Drawer>;
  const st = CELL_STATES[c.state] || CELL_STATES.undefined;
  const reasons = reasonText(c.reasons);
  const todo = c.todo || [];
  const mins = todo.reduce((n, t) => n + (t.minutes || 0), 0);
  const basis = c.basis;
  const lack = basis ? basis.items.filter((x) => x.state !== "ok") : [];
  const upcoming = lack.filter((x) => x.effective);
  const layerCount = (layer) => {
    const s = (c.slots || []).filter((x) => x.layer === layer);
    return s.length ? `${LAYERS[layer]} ${s.filter((x) => x.state === "ok").length}/${s.length}` : null;
  };
  const slotSum = ["method", "practice"].map(layerCount).filter(Boolean).join(" · ");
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
      {todo.length > 0 && (
        <section aria-label="要人做的">
          <div className="cap">要人做的（{todo.length} 件，约 {mins} 分钟）</div>
          <ul className="lst">
            {todo.map((t) => (
              <li key={`${t.action}-${t.what}`} className="sb">
                <span><b>{t.action}</b> {t.what}</span>
                <span className="sub">{t.who} · {t.minutes} 分{fill && t.fill && FILL_LINKS[t.fill] && <> · <Link to={FILL_LINKS[t.fill].to}>去做</Link></>}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {c.platform_filling && <div className="sub" style={{ color: "var(--cyan)" }}>平台在补 {c.platform_filling.count} 项，预计 {c.platform_filling.eta} 前完成，不用管</div>}
      {basis && (
        <details>
          <summary className="sub">依据条款清单 {basis.have}/{basis.need}
            {basis.need > basis.have && `（缺 ${basis.need - basis.have} 条${upcoming.length ? `，${upcoming.length} 条 ${upcoming[0].effective} 生效` : ""}）`}</summary>
          <ul className="lst" aria-label="依据条款清单">
            {basis.items.map((x) => {
              const [label, color] = SLOT_STATES[x.state] || SLOT_STATES.missing;
              return <li key={x.clause} className="sb"><span>{x.clause}</span>
                <span className="sub" style={{ color }}>{label}{x.state !== "ok" && x.reason ? ` · ${REASONS[x.reason] || x.reason}` : ""}{x.effective ? ` · ${x.effective} 生效` : ""}</span></li>;
            })}
          </ul>
        </details>
      )}
      {(c.slots || []).length > 0 && (
        <details>
          <summary className="sub">槽位明细（{slotSum}）</summary>
          <ul className="lst" aria-label="槽位明细">
            {c.slots.map((x) => {
              const [label, color] = SLOT_STATES[x.state] || SLOT_STATES.missing;
              return <li key={`${x.layer}-${x.title}`} className="sb"><span><span className="sub">{LAYERS[x.layer] || x.layer}</span> {x.title}</span>
                <span className="sub" style={{ color }}>{label}{x.state !== "ok" && x.reason ? ` · ${REASONS[x.reason] || x.reason}` : ""}</span></li>;
            })}
          </ul>
        </details>
      )}
      {fill && (c.fill || []).length > 0 && (
        <div className="row g6" aria-label="去补">
          <span className="sub">去补：</span>
          {c.fill.map((k) => FILL_LINKS[k] && <Link key={k} className="btn sm" to={FILL_LINKS[k].to}>{FILL_LINKS[k].label}</Link>)}
        </div>
      )}
    </Drawer>
  );
}

function GapFlow({ g, undefinedCells }) {
  const f = g.flow || {};
  const human = f.human || 0;
  const platform = (f.agent || 0) + (f.review || 0);
  const all = human + platform || 1;
  const byWho = Object.entries((g.rows || []).reduce((m, r) => ({ ...m, [r.who]: (m[r.who] || 0) + 1 }), {}))
    .map(([k, n]) => `${k} ${n}`).join(" · ");
  const stuck = [...(g.rows || [])].filter((r) => r.waited_days > 0).sort((a, b) => b.waited_days - a.waited_days).slice(0, 3);
  return (
    <section className="pnl pad" aria-label="缺口去向">
      <div className="sb wrap g8">
        <b>缺口去向</b>
        <span className="sub">未关闭 {f.pool ?? human + platform} 项 · 与“缺口与补齐”同一份数据</span>
        <RelLink to="/kb/gaps">看补齐方案</RelLink>
      </div>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr) minmax(0, 1fr)", gap: 12 }}>
        <div>
          <div className="row" aria-label="去向占比" style={{ height: 8, gap: 0, background: "var(--s3)" }}>
            <span style={{ width: `${(human * 100) / all}%`, background: "var(--amber)" }} />
            <span style={{ width: `${(platform * 100) / all}%`, background: "var(--cyan)" }} />
          </div>
          <div className="row sub g10 wrap mt8">
            <span className="legend hc-o">等人做 {human}{byWho && `（${byWho}）`}</span>
            <span className="legend" style={{ color: "var(--cyan)" }}>平台在补 {platform}</span>
            <span>需求未定义 {undefinedCells} 格（Agent 起草槽位中）</span>
          </div>
        </div>
        <div aria-label="卡点">
          <div className="cap">卡点</div>
          {stuck.length ? stuck.map((r) => (
            <div key={r.id} className="row g8 sub">
              <b className="mono" style={{ color: "var(--amber)" }}>{r.waited_days} 天</b>
              <span>{r.fix} · {r.who}</span><span className="mono">{r.cell || r.key}</span>
            </div>
          )) : <EmptyState title="没有卡住的缺口">新缺口会先由平台自动补，补不了的才排到人。</EmptyState>}
        </div>
      </div>
    </section>
  );
}

// 六期 B57：月度试写校准只给一行入口（上次校准日期 · 偏差格数 · 待审建议），待审卡在“我的任务”给咨询业务负责人
export function TrialLine({ t }) {
  if (!t) return null;
  const last = t.last;
  return (
    <div className="sub" aria-label="试写校准">
      上次校准：{last ? `${last.date} · 偏差 ${last.deviated}/${last.judged} 格` : "尚未校准"}
      {t.pending > 0 ? <> · <RelLink to="/my-tasks">待审建议 {t.pending} 项</RelLink></> : " · 无待审建议"}
    </div>
  );
}

// 六期 A91（54-v4 F11/F12）：去补、去处理链接（采集、投料箱、找专家）只给知识专家、知识管理员与咨询业务负责人；
// 顾问、项目经理从项目行点开只看格子状态抽屉，不出缺口处理入口。
export default function KbHealthOverview({ fill = false }) {
  const [params, setParams] = useSearchParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  // 知识管理员、咨询业务负责人、知识专家（km/ld/ex）点格跳缺口与补齐；其余（项目经理、顾问）只看简要抽屉
  const fullView = isKnowledge(user) || hasRole(user, "project_lead");
  const q = Object.fromEntries(FILTER_KEYS.filter((k) => params.get(k)).map((k) => [k, params.get(k)]));
  const qKey = JSON.stringify(q);
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [cell, setCell] = useState(null);
  const [trial, setTrial] = useState(null);
  const [gaps, setGaps] = useState(null);
  const sel = parseCellKey(params.get("cell"));
  const selKey = sel ? cellKey(...sel) : "";
  const demo = params.get("demo") === "1";

  useEffect(() => {
    const f = JSON.parse(qKey);
    (demo ? Promise.resolve(mockOverview(f)) : api.kbHealthOverview(f)).then(setD).catch(setError);
  }, [qKey, demo]);
  useEffect(() => {
    // 六期 A170：健康总览对全体业务角色只读；试写校准只给能去处理的人取，顾问不再白吃一次 403
    if (!demo && fill) api.kbTrialCalibration().then(setTrial).catch(() => setTrial(null));
    // K3：缺口去向只给能去处理的人（知识专家、知识管理员、咨询业务负责人）；取不到就不出这一块
    if (!demo && fill) api.kbGapBoard().then(setGaps).catch(() => setGaps(null));
  }, [demo, fill]);
  useEffect(() => {
    setCell(null);
    if (!selKey) return;
    const [product, domain] = parseCellKey(selKey);
    const f = { ...JSON.parse(qKey), product, domain };
    (demo ? Promise.resolve(mockCell(f)) : api.kbHealthCell(f)).then(setCell).catch(setError);
  }, [selKey, qKey, demo]);

  const update = useCallback((k, v) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    setParams(next, { replace: true });
  }, [params, setParams]);

  if (!d) return <Loading error={error} />;
  const domName = Object.fromEntries(d.domains.map((x) => [x.key, x.name]));
  const undefinedCells = d.cells.reduce((n, r) => n + d.domains.filter((x) => cellState(r.domains[x.key]) === "undefined").length, 0);
  const a = d.applied || {};
  const tone = rateTone(d.writable_rate);
  const combo = d.combo || {};

  return (
    <>
      {(d.banners || []).map((b) => (
        <div key={b.kind} role="alert" className="pnl pad row" style={{ borderColor: "var(--crim)", background: "var(--crim-d)", color: "var(--crim)", justifyContent: "space-between" }}>
          <span>⚠ {b.text}</span>{fill && (b.to || BANNER_LINKS[b.kind]) && <RelLink to={b.to || BANNER_LINKS[b.kind]}>去处理</RelLink>}
        </div>
      ))}
      <section className="pnl pad" aria-label="健康总览">
        <div className="sb wrap g8">
          <Filters d={d} q={q} set={update} />
          {d.mock && <span className="chip c-a" title="去掉地址里的 demo=1 看真实对账">演示数据 · 非真实对账</span>}
        </div>
        <div className="sub">可写率（{[combo.product, combo.industry, combo.region].filter(Boolean).join(" × ")}{combo.is_default ? "，默认组合" : ""}）</div>
        <div className="row" style={{ gap: 12, alignItems: "baseline", flexWrap: "wrap" }} aria-label="可写率">
          <span className="kpi-v" style={{ fontSize: "var(--fs-1)", color: tone ? `var(--${tone})` : undefined }}>
            {d.writable_rate == null ? "—" : `${d.writable_rate}%`}</span>
          <span style={{ color: "var(--tx2)" }}>{trendText(d.trend)}</span>
          <span className="sub" style={{ borderLeft: "1px solid var(--ln2)", paddingLeft: 10 }}>需求已定义 {d.defined_rate == null ? "—" : `${d.defined_rate}%`}</span>
          <span className="sub" aria-label="依据层可用率" style={{ borderLeft: "1px solid var(--ln2)", paddingLeft: 10 }}>依据层可用率{" "}
            <b style={{ color: d.basis_rate == null ? undefined : `var(--${d.basis_rate >= (d.basis_target ?? 95) ? "ok" : "crim"})` }}>
              {d.basis_rate == null ? "—" : `${d.basis_rate}%`}</b> · 门槛 {d.basis_target ?? 95}%</span>
        </div>
        <Trend trend={d.trend} />
      </section>
      {fill && gaps && <GapFlow g={gaps} undefinedCells={undefinedCells} />}
      <section className="pnl pad" aria-label="热力图">
        <div className="tbl-wrap">
          <table className="hm" aria-label="知识健康热力图">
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
        <div className="row sub g10 wrap" aria-label="图例">
          <span className="legend hc-g">可写</span>
          <span className="legend hc-o">勉强</span>
          <span className="legend hc-r hc-x">不能写</span>
          <span className="legend hc-n">未定义 {undefinedCells} 格</span>
          <span>· 大字 = 可写章节 / 影响章节，角标 = 原因（没有 / 过时 / 不可信 / 找不到）；格内不打分，百分比只在行头与顶部汇总</span>
          <span>· 当前筛选：{a.industry || "默认"} · {a.region || "默认"} · {a.product || "全部"}</span>
        </div>
        <div className="sub">点格子看卡在哪 · 规则 <span className="mono">{d.rules_version}</span>{d.updated_at ? ` · ${d.updated_at}更新` : ""} ·
          可写率只算知识这一侧，客户资料未到的在项目页单列；只说明知识能否支撑差距分析与整改建议。</div>
        <TrialLine t={trial} />
      </section>
      {sel && (fullView ? <CellDrawer title={`${sel[0]} × ${domName[sel[1]] || sel[1]}`} c={cell} fill={fill} onClose={() => update("cell", "")} />
        : <CellBrief title={`${sel[0]} × ${domName[sel[1]] || sel[1]}`} c={cell} onClose={() => update("cell", "")} />)}
    </>
  );
}
