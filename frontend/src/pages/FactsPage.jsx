// 六期 #1180：中期材料 › 事实清单 = 事实清单工作台（总成 5.3，示意 54-v4 `#n3-facts`），替换四期分析页。
// 差距判定的唯一输入：问卷、访谈、观察、资料 → 事实。左栏按控制域分大纲，中间事实表（F 编号、来源引用、置信、改 / 确认 / 标缺证），
// 右栏审阅 / 依据 / 版本三页签。待你确认清零后提交“确认并开始判定”进 报告 › 判定例外（程序自动初判）；缺证不挡提交，报告写缺证说明。
// #1186 补齐 54-v4：工作台外壳（版本、导入离线修改、导入客户批注、导出——D3 客户确认版 Excel），条件清单，
// 改事实回写（被报告引用的章标“需更新”，差距判定现算），标缺证进 现场访谈 › 回收，v1 已确认 / 新证据到后 v1.1 重新定稿。
// 专家判断台在 报告 › 判定例外，方案取舍在 方案与制度 › 目标方案。
import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { ProjectLoading } from "../components/common.jsx";
import { EmptyState, RelLink } from "../components/kit.jsx";
import { Legend, Ring } from "../components/charts.jsx";
import { head, useProject } from "./ProjectPages.jsx";

const base = (code) => `/project/${encodeURIComponent(code)}`;
const SOURCE = { evidence: "现场证据", document: "资料", oral: "访谈口述", self: "客户自评", extract: "资料抽取（待核对）" };
// 六期 #1232：来源构成环（54 v4 去文字墙：事实清单用来源构成环，旁边一句结论）。一色一义：现场证据绿、资料青、口述琥珀、自评灰、待核对红
const SOURCE_COLOR = { evidence: "var(--ok)", document: "var(--cyan)", oral: "var(--amber)", self: "var(--tx3)", extract: "var(--crim)" };
export function sourceParts(list) {
  const n = {};
  for (const f of list) { const k = SOURCE[f.source] ? f.source : "other"; n[k] = (n[k] || 0) + 1; }
  const total = list.length || 1;
  return Object.keys(SOURCE).concat("other").filter((k) => n[k])
    .map((k) => ({ label: SOURCE[k] || "未注明", value: n[k], color: SOURCE_COLOR[k] || "var(--s3)", pct: Math.round((n[k] / total) * 100) }));
}
const CHANNEL = { prefill: "资料预填", self: "自评", onsite: "现场", discussion: "座谈", self_assess: "自评", revise: "事实清单更正" };
export const STATUS = { auto: ["自动确认", "c-g"], confirmed: ["已确认", "c-g"], pending: ["待你确认", "c-a"], evidence: ["缺证", "c-r"], prefill: ["资料预填待核对", "c-n"] };
const NO_DOMAIN = "未分域";
const SURVEY = new Set(["self", "self_assess"]), TALK = new Set(["onsite", "discussion"]);

// 置信分级：现场证据、资料为高，访谈口述为中，其余为低
export const level = (f) => (f.credibility >= 3 ? "高" : f.credibility === 2 ? "中" : "低");
export const fno = (f) => `F-${String(f.id).padStart(2, "0")}`;
const needsYou = (f) => f.fact_status === "pending" || f.fact_status === "evidence" || f.conflict;
const domainOf = (f) => f.domain || NO_DOMAIN;
export const current = (facts) => (facts || []).filter((f) => f.kind === "closed" && f.fact_status !== "superseded" && f.fact_status !== "prefill");

// 来源引用：同题的问卷 × n、访谈 × n、资料证据编号、事实清单更正
export function sourceRefs(f, all) {
  const group = (all || []).filter((a) => a.qid === f.qid);
  const n = (set) => group.filter((a) => set.has(a.channel)).length;
  const codes = [...new Set(group.filter((a) => a.channel === "prefill").flatMap((a) => (a.text || "").split("、")).filter(Boolean))];
  const out = [];
  if (n(SURVEY)) out.push(`问卷×${n(SURVEY)}`);
  if (n(TALK)) out.push(`访谈×${n(TALK)}`);
  out.push(...codes);
  if (group.some((a) => a.channel === "revise")) out.push("项目组更正");
  return out.join(" · ") || "—";
}

// 版本：没开过客户确认 = v0 草稿；客户确认轮次进行中 = 客户确认中；确认后全部闭环 = v1 已确认；确认后又有新事实 = v1.1 重新定稿
export function deskState(c) {
  if (!c || !c.round) return { key: "draft", ver: "v0 草稿" };
  if (c.status === "confirmed") return c.done ? { key: "done", ver: "v1 已确认" } : { key: "reopen", ver: "v1.1 草稿" };
  return { key: "work", ver: "v0 客户确认中" };
}

// issue 2008（60-v10 p59-mid-pack）：领域 × 来源热图（问卷 / 访谈 / 资料 / 观察，红框 = 本格有冲突）
export const HEAT_COLS = ["问卷", "访谈", "资料", "观察"];
export const heatCol = (f) => (f.source === "evidence" ? "观察" : f.channel === "prefill" || f.source === "document" || f.source === "extract" ? "资料"
  : SURVEY.has(f.channel) || f.source === "self" ? "问卷" : "访谈");
export function heatRows(list) {
  const doms = [...new Set(list.map(domainOf))];
  return doms.map((d) => {
    const inD = list.filter((f) => domainOf(f) === d);
    return [d, HEAT_COLS.map((c) => { const xs = inD.filter((f) => heatCol(f) === c); return [xs.length, xs.some((f) => f.conflict)]; })];
  });
}
function DomSrcHeat({ list }) {
  const rows = heatRows(list);
  return (
    <div aria-label="领域 × 来源热图">
      <div className="cap mb8">领域 × 来源 · 事实条数（红框 = 有冲突）</div>
      <div className="tbl-wrap">
      <table className="tbl">
        <thead><tr><th>领域</th>{HEAT_COLS.map((c) => <th key={c}>{c}</th>)}</tr></thead>
        <tbody>{rows.map(([d, cells]) => (
          <tr key={d}><td className="sub">{d}</td>{cells.map(([n, bad], i) => (
            <td key={HEAT_COLS[i]} title={`${d} · ${HEAT_COLS[i]} ${n} 条${bad ? " · 有冲突" : ""}`}><span className={`heat h${Math.min(4, Math.ceil(n / 3))}${bad ? " over" : ""}`}>{n || ""}</span></td>
          ))}</tr>
        ))}</tbody>
      </table>
      </div>
    </div>
  );
}

// 回收清单里的缺证事实（现场访谈 › 回收 › 资料 挂这块）
export function MissingFacts({ code }) {
  const [facts, setFacts] = useState(null);
  useEffect(() => { api.surveyFacts(code).then(setFacts).catch(() => setFacts([])); }, [code]);
  const rows = current(facts).filter((f) => f.fact_status === "evidence");
  if (!rows.length) return null;
  return (
    <section className="pnl pad mt8" aria-label="缺证事实">
      <div className="sb"><span className="cap">缺证事实 {rows.length}</span><span className="sub">在事实清单标了缺证，补证回来到事实清单确认</span></div>
      <ul className="lst">
        {rows.map((f) => <li key={f.id} className="sub"><span className="mono">{fno(f)}</span> {f.respondent_role}：{f.label || f.text}（{sourceRefs(f, facts)}）</li>)}
      </ul>
    </section>
  );
}

function FileBtn({ label, disabled, onFile }) {
  return (
    <label className="u-btn sm">{label}
      <input type="file" accept=".xlsx" hidden disabled={disabled} aria-label={label}
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onFile(f); }} />
    </label>
  );
}

const SIDE = [["review", "审阅"], ["basis", "依据"], ["ver", "版本"]];
const VIEWS = [["low", "低置信"], ["all", "全部"], ["source", "按来源"], ["cited", "被报告引用"]];

export function FactsPage({ code }) {
  const { p, error, load } = useProject(code);
  const [facts, setFacts] = useState(null);
  const [spots, setSpots] = useState([]);
  const [cc, setCc] = useState(null);         // D3 客户确认状态
  const [err, setErr] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [dom, setDom] = useState("");          // "" = 全部域
  const [view, setView] = useState("low");
  const [side, setSide] = useState("review");
  const [sel, setSel] = useState(null);
  const [role, setRole] = useState("");        // 确认人角色（确认、改事实共用）
  const [edit, setEdit] = useState(null);      // { id, value }
  const [changed, setChanged] = useState({});  // 事实 id → 本次改动影响的报告章
  const [notes, setNotes] = useState({});      // 客户异议项 id → 修改后的事实
  const loadFacts = useCallback(() => {
    api.surveyFacts(code).then((r) => { setFacts(r); setErr(""); }).catch((e) => { setFacts([]); setErr(e.message); });
    api.surveySpotChecks(code).then(setSpots).catch(() => setSpots([]));
    api.d3Confirm(code).then(setCc).catch(() => setCc(null));
  }, [code]);
  useEffect(() => { loadFacts(); }, [loadFacts]);
  if (!p) return <ProjectLoading code={code} error={error} onRetry={load} />;
  const b = base(p.code);
  const run = async (fn, ok) => {
    setBusy(true); setErr(""); setMsg("");
    try { const r = await fn(); if (ok) setMsg(ok(r)); loadFacts(); } catch (e) { setErr(e.message || "操作失败"); } finally { setBusy(false); }
  };
  const list = current(facts);
  const domains = [...new Set(list.map(domainOf))];
  const pending = list.filter((f) => f.fact_status === "pending").length;
  const missing = list.filter((f) => f.fact_status === "evidence").length;
  const conflict = list.filter((f) => f.conflict).length;
  const settledAt = (lv) => list.filter((f) => level(f) === lv && f.fact_status !== "pending").length;
  const lowPending = list.filter((f) => level(f) === "低" && f.fact_status === "pending").length;
  const inDom = list.filter((f) => !dom || domainOf(f) === dom);
  const views = { low: inDom.filter((f) => needsYou(f) || f.id in changed), all: inDom, source: [...inDom].sort((x, y) => y.credibility - x.credibility || x.id - y.id), cited: inDom.filter((f) => f.report?.length) };
  const rows = views[view];
  const cur = list.find((f) => f.id === sel) || rows[0];
  const same = cur ? (facts || []).filter((f) => f.qid === cur.qid && f.id !== cur.id && f.kind === "closed") : [];
  const st = deskState(cc);
  const locked = new Set(cc?.status === "confirmed" ? (cc.items || []).filter((i) => i.resolved).map((i) => i.key) : []);
  const disputes = (cc?.items || []).filter((i) => i.result === "dispute" || i.result === "evidence");
  const revised = list.filter((f) => f.channel === "revise");
  const who = role.trim();
  const reportText = (refs) => `报告 ${refs.join("、")} 已重算`;
  const cond = [
    [`高置信 ${settledAt("高")} 条、中置信 ${settledAt("中")} 条（Agent 已审）`, true],
    [lowPending ? `低置信 ${lowPending} 条待确认` : "低置信已确认", !lowPending],
    [conflict ? `冲突 ${conflict} 条待定案` : "冲突已定案", !conflict],
    // #1243（#1228 Q3）：客户确认不卡调研 → 分析（那道关只看资料回收），中期汇报（分析 → 设计）前须全部闭环
    [st.key === "done" ? "客户确认已全部闭环" : "客户确认：中期汇报（分析 → 设计）前须全部闭环", st.key === "done"],
  ];
  const doImport = (f) => run(() => api.d3ConfirmImport(p.code, f),
    (r) => `已导入第 ${r.round} 轮客户确认：认可 ${r.agree} 条，有异议 ${r.dispute} 条${r.skipped ? `，${r.skipped} 行对不上编号未收` : ""}`);
  const saveEdit = (f) => run(() => api.reviseSurveyFact(p.code, f.id, edit.value, who), (r) => {
    setChanged((c) => ({ ...c, [r.id]: r.report || [] }));
    setEdit(null);
    setSel(r.id);
    return r.report?.length ? `${fno(r)} 已改，${reportText(r.report)}（相关小节标“需更新”）` : `${fno(r)} 已改，差距判定已重算`;
  });
  const action = (f) => {
    if (edit?.id === f.id) {
      return (
        <span className="row wrap">
          <select className="sm" aria-label={`改 ${fno(f)}`} value={edit.value} onChange={(e) => setEdit({ ...edit, value: e.target.value })}>
            {(f.options || []).map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}
          </select>
          <button type="button" className="u-btn sm" disabled={busy || !who || edit.value === f.value} onClick={() => saveEdit(f)}>保存</button>
          <button type="button" className="u-btn sm" onClick={() => setEdit(null)}>取消</button>
        </span>
      );
    }
    const refs = changed[f.id] ?? (f.channel === "revise" ? f.report : null);
    return (
      <span className="row wrap">
        {refs && <span className="sub">{refs.length ? reportText(refs) : "差距判定已重算"}</span>}
        {(f.fact_status === "pending" || f.fact_status === "evidence") &&
          <button type="button" className="u-btn sm" disabled={busy || !who} onClick={() => run(() => api.confirmSurveyFact(p.code, f.id, who))}>确认</button>}
        {f.fact_status === "pending" &&
          <button type="button" className="u-btn sm" disabled={busy} onClick={() => run(() => api.needEvidence(p.code, f.id), () => `${fno(f)} 已标缺证，进 现场访谈 › 回收`)}>标缺证</button>}
        {locked.has(f.qid) ? <span className="u-chip c-n">客户已确认 · 只读</span>
          : f.options?.length > 0 && <button type="button" className="u-btn sm" disabled={busy} onClick={() => setEdit({ id: f.id, value: f.value })}>改</button>}
      </span>
    );
  };
  return (
    <>
      {head(p, "事实清单")}
      <div className="pnl pad sb mb8" aria-label="事实状态">
        <span className="sub">高置信 {settledAt("高")} · 中置信 {settledAt("中")}（Agent 已审）· 低置信 {lowPending} 条待确认</span>
        <span className="row">
          <span className={`u-chip ${pending ? "c-a" : "c-g"}`}>待你确认 {pending}</span>
          <span className={`u-chip ${conflict ? "c-a" : "c-n"}`}>冲突 {conflict}</span>
          <span className={`u-chip ${missing ? "c-r" : "c-n"}`}>缺证 {missing}</span>
        </span>
      </div>
      {list.length > 0 && (() => {
        const parts = sourceParts(list);
        const firm = list.filter((f) => f.source === "evidence" || f.source === "document").length;
        return (
          <div className="pnl pad row g12 wrap mb8" aria-label="来源构成">
            <Ring parts={parts} center={list.length} label="事实来源构成" />
            <div><Legend parts={parts} /><div className="sub mt6">有资料或现场证据支撑 {Math.round((firm / list.length) * 100)}%，其余靠口述或自评，低置信的在下面确认。</div></div>
            <DomSrcHeat list={list} />
          </div>
        );
      })()}
      <ul className="pnl pad lst mb8" aria-label="条件">
        {cond.map(([t, ok]) => <li key={t} className="row"><span className={`u-chip ${ok ? "c-g" : "c-a"}`}>{ok ? "已满足" : "待处理"}</span><span className="sub">{t}</span></li>)}
      </ul>
      {st.key === "done" && <div className="pnl pad mb8" role="status">事实清单 v1 已确认（客户确认全部闭环）；新证据到后自动打开 v1.1 重新定稿。</div>}
      {st.key === "reopen" && (
        <div className="note-amber mb8" role="status">
          <b>基于 v1 重新打开 → v1.1 草稿</b>（新证据到后重新定稿）：{(cc.missing || []).join("；")}。下游报告受影响段落标“需更新”。
        </div>
      )}
      <div className="pnl pad sub mb8" role="note">差距判定的唯一输入：问卷、访谈、观察、资料 → 事实。你只确认低置信和冲突的；事实错了只在这里改，报告自动重算受影响段落。</div>
      <div className="pnl pad row wrap mb8" aria-label="事实清单 工作台">
        <b>事实清单</b>
        <span className="u-chip c-n mono">{st.ver}</span>
        <span className="u-chip c-c">表格视图</span>
        <span className="f1" />
        <FileBtn label="导入离线修改" disabled={busy || !cc?.round} onFile={doImport} />
        <FileBtn label="导入客户批注" disabled={busy || !cc?.round} onFile={doImport} />
        <button type="button" className="u-btn sm" disabled={busy || !list.length}
          onClick={() => run(() => api.d3ConfirmExport(p.code), (r) => `已导出 ${r?.name || "事实清单客户确认版"}（自动登记轮次）；平台不发邮件，请经公司渠道交客户`)}>导出（自动登记）</button>
      </div>
      {msg && <div className="sub mb8" role="status">{msg}</div>}
      {err && <div className="err" role="alert">{err}</div>}
      {facts && !list.length ? (
        <EmptyState title="还没有事实">问卷、访谈、观察和资料回收后，程序自动转成事实列在这里。<Link to={`${b}/n2-run?tab=collect`}>去 现场调研 › 回收</Link></EmptyState>
      ) : (
        <div className="kb3">
          <nav className="pnl pad" aria-label="大纲">
            <div className="cap">大纲 · {domains.length} 域</div>
            <ul className="lst">
              <li><button type="button" className={`u-btn sm${dom ? "" : " on"}`} aria-pressed={!dom} onClick={() => setDom("")}>全部</button></li>
              {domains.map((d) => {
                const open = list.some((f) => domainOf(f) === d && needsYou(f));
                return (
                  <li key={d} className="sb">
                    <button type="button" className={`u-btn sm${dom === d ? " on" : ""}`} aria-pressed={dom === d} onClick={() => setDom(d)}>{d}</button>
                    <span className={`u-chip ${open ? "c-a" : "c-g"}`}>{open ? "待看" : "已定"}</span>
                  </li>
                );
              })}
            </ul>
          </nav>
          <section className="pnl pad" aria-label="事实表">
            <div className="sb">
              <span className="row" role="group" aria-label="筛选">
                {VIEWS.map(([k, n]) => (
                  <button key={k} type="button" className={`u-btn sm${view === k ? " on" : ""}`} aria-pressed={view === k} onClick={() => setView(k)}>
                    {n}{k === "source" ? "" : ` ${views[k].length}`}
                  </button>
                ))}
              </span>
              <input aria-label="确认人角色" className="inp w-s" maxLength={32} placeholder="确认人角色（确认、改时填）" value={role} onChange={(e) => setRole(e.target.value)} />
            </div>
            <div className="cap mt8">{dom || "全部域"} <span className="mono">{rows.length}</span></div>
            {!rows.length ? <div className="sub">这里没有要你看的事实</div> : (
              <div className="tbl-wrap">
                <table className="tbl">
                  <thead><tr><th>编号</th><th>事实</th><th>来源</th><th>置信</th><th>状态</th><th /></tr></thead>
                  <tbody>
                    {rows.map((f) => {
                      const [stt, tone] = STATUS[f.fact_status] || [f.fact_status, "c-n"];
                      return (
                        <tr key={f.id} aria-selected={cur?.id === f.id}>
                          <td className="mono">{fno(f)}</td>
                          <td>
                            <button type="button" className="rowbtn" onClick={() => setSel(f.id)}>{f.respondent_role}：{f.label || f.text}</button>
                            {f.channel === "revise" && <> <span className="u-chip c-a">已改</span></>}
                          </td>
                          <td className="sub">{sourceRefs(f, facts)}</td>
                          <td><span className={`u-chip ${level(f) === "低" ? "c-a" : "c-c"}`}>{level(f)}</span></td>
                          <td><span className={`u-chip ${tone}`}>{stt}</span>{f.conflict && <span className="u-chip c-a">冲突</span>}</td>
                          <td>{action(f)}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>
          <aside className="pnl pad" aria-label="右栏">
            <div className="u-tabs" role="tablist" aria-label="右栏页签">
              {SIDE.map(([k, n]) => <button key={k} type="button" role="tab" aria-selected={side === k} className={side === k ? "on" : ""} onClick={() => setSide(k)}>{n}</button>)}
            </div>
            {side === "review" && (
              <div aria-label="审阅" className="mt8">
                <div className="sub">低置信 {lowPending} 条待确认{missing ? `，缺证 ${missing} 条（报告中写缺证说明）` : ""}；在等回收的可先“标缺证”。</div>
                {disputes.length > 0 && <div className="cap mt8">客户异议 {disputes.length}</div>}
                {disputes.map((i) => (
                  <div key={i.id} className="mt8">
                    <div className="sub">{i.fact}{i.value ? `（${i.value}）` : ""} <span className="u-chip c-a">{i.result_name}</span></div>
                    <input aria-label="修改后的事实" className="inp" maxLength={2000} placeholder="修改后的事实（选修改时填）" value={notes[i.id] || ""}
                      onChange={(e) => setNotes({ ...notes, [i.id]: e.target.value })} />
                    <span className="row wrap mt6">
                      {i.result === "dispute" && <button type="button" className="u-btn sm" disabled={busy} onClick={() => run(() => api.d3ConfirmResolve(p.code, i.id, "evidence"))}>补证</button>}
                      <button type="button" className="u-btn sm" disabled={busy || !(notes[i.id] || "").trim()} onClick={() => run(() => api.d3ConfirmResolve(p.code, i.id, "change", notes[i.id]))}>修改</button>
                      <button type="button" className="u-btn sm" disabled={busy} onClick={() => run(() => api.d3ConfirmResolve(p.code, i.id, "accept"))}>认可</button>
                    </span>
                  </div>
                ))}
                {spots.length > 0 && <div className="cap mt8">自动确认抽检 {spots.length}</div>}
                {spots.map((f) => (
                  <div key={`s${f.id}`} className="row wrap mt6">
                    <span className="sub">{fno(f)} {f.respondent_role}：{f.label}</span>
                    <button type="button" className="u-btn sm" disabled={busy} onClick={() => run(() => api.spotCheck(p.code, f.id, true))}>没问题</button>
                    <button type="button" className="u-btn sm" disabled={busy} onClick={() => run(() => api.spotCheck(p.code, f.id, false))}>有问题，退回重定</button>
                  </div>
                ))}
              </div>
            )}
            {side === "basis" && (
              <div aria-label="依据" className="mt8">
                {!cur ? <div className="sub">点事实看依据</div> : (
                  <>
                    <div><span className="mono">{fno(cur)}</span> {cur.respondent_role}：{cur.label || cur.text}</div>
                    <div className="sub">来源：{SOURCE[cur.source] || "未注明"} · 渠道：{CHANNEL[cur.channel] || "未注明"} · 置信 {level(cur)}</div>
                    <div className="sub">来源引用：{sourceRefs(cur, facts)}</div>
                    {cur.report?.length > 0 && <div className="sub">被报告引用：{cur.report.join("、")}</div>}
                    {cur.confirmed_role && <div className="sub">确认人：{cur.confirmed_role}</div>}
                    {same.length > 0 && (
                      <>
                        <div className="cap mt8">同题其他回答</div>
                        <ul className="lst">
                          {same.map((f) => (
                            <li key={f.id} className="sub">{f.respondent_role}：{f.label || f.text}（{SOURCE[f.source] || "未注明"}{f.fact_status === "superseded" ? " · 已替代" : ""}）</li>
                          ))}
                        </ul>
                      </>
                    )}
                  </>
                )}
              </div>
            )}
            {side === "ver" && (
              <ul aria-label="版本" className="lst mt8">
                <li className="sub">当前：{st.ver}</li>
                {cc?.round ? <li className="sub">客户确认第 {cc.round} 轮 · {cc.status === "confirmed" ? "已全部闭环" : `进行中（未回 ${cc.counts?.unanswered ?? 0} 条）`}</li>
                  : <li className="sub">还没导出客户确认版</li>}
                {revised.map((f) => <li key={f.id} className="sub"><span className="mono">{fno(f)}</span> 已改{f.confirmed_role ? `（确认人 ${f.confirmed_role}）` : ""}</li>)}
              </ul>
            )}
          </aside>
        </div>
      )}
      <div className="pnl pad sub mt8" role="note" aria-label="回写规则">
        回写规则：改事实 → 差距判定与报告引用处自动重算并标“需更新”；在报告里改到涉及事实的句子时，会提示“回写事实清单”，不会出现报告与事实各说各话。事实清单作为中期汇报附件请客户确认。
      </div>
      <div className="pnl pad sb mt8" aria-label="提交">
        <span className="sub">
          {pending ? `还有 ${pending} 条待你确认` : "待你确认已清零，程序对全部评估项自动初判"}
          {missing ? ` · 缺证 ${missing} 条，报告写缺证说明` : ""}
        </span>
        {pending || !facts ? <button type="button" className="u-btn pri" disabled>确认并开始判定</button>
          : <Link className="u-btn pri" to={`${b}/n3-report?tab=judge`}>确认并开始判定</Link>}
      </div>
      <div className="row mt8">
        <RelLink to={`${b}/n3-report?tab=judge`}>中期材料 › 差距报告 › 判定例外</RelLink>
        <RelLink to={`${b}/n2-run?tab=collect`}>现场调研 › 回收（缺证来源、访谈后待确认）</RelLink>
      </div>
    </>
  );
}
