// issue 1229（54-v4 M6.change / 交付管理 › 变更）：变更登记册只留一份表——编号、内容、类型、来源、对照基线、影响（Agent 评估）、状态；
// issue 1333：按底稿 f-change 加“对照基线”列（对照合同要点卡的一句结论，后端 baseline_check），判定并入状态列。
// 待判定的点“去判定”在抽屉里三选一（范围内澄清 / 范围内调整 / 正式变更）；正式变更出变更单给客户签，签回后基线升版。
// 页头一张图：合同工期对照“合同 + 已生效变更”的累计工期（天），待定的虚线外推，图旁一句结论（设计总成 v2 第 221 行“去文字墙”）。
// 六期去人日：影响只记工期（天）与交付件增减；每条可点“对照合同基线”看起止日、交付件清单的合同值 / 当前 / 变更后。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { blockedReason, can } from "../allowed.js";
import { notifyTodos } from "../cockpit/view.js";
import { delivName } from "../delivNames.js";
import { LoadFail, Loading } from "./common.jsx";
import { EmptyState } from "./kit.jsx";
import ChangeDialog from "./ChangeForm.jsx";
import ClientFileBench from "./ClientFileBench.jsx";
import Drawer from "./Drawer.jsx";

const VERDICTS = [["clarify", "范围内澄清", "只记录，不动计划"], ["adjust", "范围内调整", "不动费用工期，项目经理定"],
  ["formal", "正式变更", "客户书面确认 + 商务；签回后基线升版"]];
const VERDICT_TONE = { clarify: "c-n", adjust: "c-c", formal: "c-a" };
const JUDGE = ["clarify", "adjust", "formal"];
const fmt = (n) => `${n > 0 ? "+" : ""}${n}`;

export function impactText(o) {
  const parts = [];
  const im = o.impact || {};
  const dl = im.deliverables || {};
  if (im.duration_days) parts.push(`工期 ${fmt(im.duration_days)} 天`);
  if (dl.add?.length) parts.push(`新增 ${dl.add.join("、")}`);
  if (dl.remove?.length) parts.push(`去掉 ${dl.remove.map((x) => delivName(x)).join("、")}`);
  if (o.affects?.length) parts.push(`影响 ${o.affects.map((x) => delivName(x)).join("、")}`);
  if (o.commercial) parts.push("超出合同");
  return parts.join(" · ") || "待评估";
}

export function chartConclusion(s) {
  const c = s.contract_duration || 0, e = s.duration_effective || 0, p = s.duration_pending || 0;
  if (!c) return s.conclusion;
  const pct = Math.round((e / c) * 100);
  let t = `合同工期 ${c} 天，已生效变更 ${fmt(e)} → ${c + e} 天（${fmt(pct)}%）`;
  if (p) t += `；待判定和待签认的 ${fmt(p)} 天若都生效，到 ${c + e + p} 天`;
  return t;
}

// 累计工期对照合同工期：灰虚线 = 合同；青色阶梯 = 合同 + 已生效变更累计；琥珀虚线 = 加上待定变更后的预测
export function CumChart({ s }) {
  const W = 640, H = 130, L = 8, R = 120, T = 14, B = 22;
  const c = s.contract_duration || 0;
  const pts = [{ label: "合同", v: c }, ...(s.series || []).map((x) => ({ label: x.reg_code, v: c + x.cum }))];
  const last = pts[pts.length - 1].v;
  const end = last + (s.duration_pending || 0);
  const vals = [c, ...pts.map((x) => x.v), end];
  const lo = Math.min(...vals) * 0.9, hi = Math.max(...vals) * 1.05 || 1;
  const n = pts.length + (s.duration_pending ? 1 : 0);
  const x = (i) => L + (n > 1 ? (i * (W - L - R)) / (n - 1) : 0);
  const y = (v) => T + (H - T - B) * (1 - (v - lo) / (hi - lo || 1));
  const step = pts.map((p, i) => (i ? `L${x(i)},${y(pts[i - 1].v)} L${x(i)},${y(p.v)}` : `M${x(0)},${y(p.v)}`)).join(" ");
  return (
    <figure className="m0" aria-label="累计工期对照合同工期">
      <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img">
        <line x1={L} x2={W - R} y1={y(c)} y2={y(c)} stroke="var(--tx3)" strokeDasharray="4 3" />
        <text x={W - R + 6} y={y(c) + 4} fill="var(--tx3)" fontSize="11">合同 {c} 天</text>
        <path d={step} fill="none" stroke="var(--cyan)" strokeWidth="2" />
        {pts.map((p, i) => <g key={p.label}><circle cx={x(i)} cy={y(p.v)} r={3.5} fill="var(--cyan)" />
          <text x={x(i)} y={H - 6} fill="var(--tx3)" fontSize="10" textAnchor="middle">{p.label}</text></g>)}
        {s.duration_pending ? <g>
          <line x1={x(pts.length - 1)} x2={x(n - 1)} y1={y(last)} y2={y(end)} stroke="var(--amber)" strokeWidth="2" strokeDasharray="4 3" />
          <circle cx={x(n - 1)} cy={y(end)} r={3.5} fill="var(--amber)" />
          <text x={x(n - 1)} y={H - 6} fill="var(--tx3)" fontSize="10" textAnchor="middle">待定</text></g> : null}
        <text x={W - R + 6} y={y(s.duration_pending ? end : last) - 4} fill="var(--cyan)" fontSize="11">{s.duration_pending ? end : last} 天</text>
      </svg>
      <figcaption className="sub">{chartConclusion(s)}</figcaption>
    </figure>
  );
}

// 对照合同基线：关口 0 锁定的合同值 / 当前（含已接受的变更）/ 本条变更后
function Impact({ code, o, onClose }) {
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback(() => {
    setFailed(false);
    api.changeImpact(code, o.id).then(setD).catch(() => setFailed(true));
  }, [code, o.id]);
  useEffect(load, [load]);
  return (
    <Drawer title={`对照合同基线 · ${o.reg_code}`} onClose={onClose}>
      {failed ? <LoadFail what="对照合同基线" onRetry={load} /> : !d ? <Loading /> : <>
        <div className="sub">{d.locked ? `合同基线：项目启动放行时锁定；当前范围基线 v${d.baseline_version}` : "还没锁定合同基线，按全景当前值对照"}</div>
        <div className="note-amber">{d.conclusion}</div>
        {d.rows.length ? (
          <div className="tbl-wrap">
            <table className="tbl" aria-label="对照合同基线">
              <thead><tr><th>项</th><th>合同基线</th><th>当前</th><th>变更后</th></tr></thead>
              <tbody>{d.rows.map((x) => (
                <tr key={x.key}><td>{x.label}</td><td>{x.baseline || "—"}</td><td>{x.current || "—"}</td>
                  <td>{x.changed ? <span className="u-chip c-a">{x.after}</span> : (x.after || "—")}</td></tr>))}</tbody>
            </table>
          </div>) : null}
      </>}
    </Drawer>
  );
}

function Judge({ code, o, onClose, onDone }) {
  const [pick, setPick] = useState(o.commercial ? "formal" : "adjust");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function go(decision) {
    setBusy(true);
    setError("");
    try {
      await api.decideChangeOrder(code, o.id, decision, comment.trim());
      onDone();
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }
  return (
    <Drawer title={`变更判定 · ${o.reg_code}`} onClose={onClose}>
      <div className="sub">{o.request} · 来源 {o.origin || o.source} · 记录人 {o.created_by}</div>
      <div className="note-amber">影响评估：{impactText(o)}。建议：{o.commercial ? "正式变更" : "范围内调整"}。</div>
      <div className="opts" role="radiogroup" aria-label="三选一判定">
        {VERDICTS.map(([k, n, d]) => {
          const off = k === "adjust" && o.commercial;
          return (
            <button key={k} type="button" role="radio" aria-checked={pick === k} disabled={off || !can(o, k)}
              className={`opt${pick === k ? " rec" : ""}`} onClick={() => setPick(k)}>
              <b>{n}</b><span className="sub">{off ? "超出合同的只能判为正式变更" : d}</span>
            </button>);
        })}
      </div>
      <textarea aria-label="判定意见" rows={2} value={comment} onChange={(e) => setComment(e.target.value)} placeholder="可写一句意见（选填）" />
      {error && <div className="sub err" role="alert">{error}</div>}
      <div className="row g6">
        <button className="u-btn pri" disabled={busy} onClick={() => go(pick)}>确定</button>
        <button className="u-btn sm" onClick={onClose}>稍后</button>
        {can(o, "reject") && <button className="u-btn sm" disabled={busy} onClick={() => go("reject")}>不通过</button>}
      </div>
    </Drawer>
  );
}

export default function ChangeRegister({ code }) {
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState(false);
  const [judge, setJudge] = useState(null);
  const [view, setView] = useState(null);
  const [adding, setAdding] = useState(false);
  const [msg, setMsg] = useState("");
  const load = useCallback(() => {
    setFailed(false);
    api.changeOrders(code).then(setD).catch(() => setFailed(true));
  }, [code]);
  useEffect(load, [load]);
  if (failed) return <LoadFail what="变更登记册" onRetry={load} />;
  if (!d) return <Loading />;
  const items = d.items || [];
  const s = d.summary || {};
  const signed = async (o) => {
    setMsg("");
    try { await api.decideChangeOrder(code, o.id, "agreement_signed"); load(); notifyTodos(); } catch (e) { setMsg(e.message); }
  };
  const formal = items.filter((o) => o.verdict === "formal" && ["agreement", "effective"].includes(o.status));
  return (
    <section className="pnl pad mb12" aria-label="变更登记册">
      <div className="sb">
        <span className="row g6"><b>变更登记册</b><span className="u-chip c-n">范围基线 v{s.baseline || 1}</span></span>
        <button className="u-btn pri" onClick={() => setAdding(true)}>＋ 记为变更</button>
      </div>
      <div className="sub">客户额外需求、范围、时间、人员变化都记在这里；任何页面点“记为变更”即可。锁定后的改动由项目经理三选一判定。</div>
      {msg && <div className="sub" role="status">{msg}</div>}
      {s.contract_duration ? <CumChart s={s} /> : <div className="sub">{s.conclusion}</div>}
      {items.length ? (
        <div className="tbl-wrap">
          <table className="tbl" aria-label="变更登记表">
            <thead><tr><th>编号</th><th>内容</th><th>类型</th><th>来源</th><th>对照基线</th><th>影响（Agent 评估）</th><th>状态</th></tr></thead>
            <tbody>{items.map((o) => {
              const judgeable = JUDGE.some((k) => can(o, k)) && o.status === "draft";
              return (
                <tr key={o.id}>
                  <td>{o.reg_code}</td><td>{o.request}</td><td>{o.kind_name}</td><td>{o.origin || o.source}</td>
                  <td>{o.baseline_check || "—"}</td>
                  <td><span className="row g6">{impactText(o)}<button className="u-btn sm" onClick={() => setView(o)}>对照合同基线</button></span></td>
                  <td>{o.status === "draft"
                    ? <span className="row g6"><span className="u-chip c-a">待项目经理评估</span>
                      <span className="sub">建议：{o.commercial ? "正式变更" : "范围内调整"}</span>
                      {judgeable ? <button className="u-btn pri" onClick={() => setJudge(o)}>去判定</button>
                        : <span className="sub" role="note">待项目经理判定 · {blockedReason(o, "formal")}</span>}</span>
                    : <span className="row g6">{o.verdict && <span className={`u-chip ${VERDICT_TONE[o.verdict]}`}>{o.verdict_name}</span>}
                      <span className={`u-chip ${o.status === "effective" || o.status === "recorded" ? "c-g" : o.status === "rejected" ? "c-n" : "c-a"}`}>{o.status_name}</span>
                      {o.status === "agreement" && can(o, "agreement_signed") && <button className="u-btn sm" onClick={() => signed(o)}>客户已签回</button>}</span>}</td>
                </tr>);
            })}</tbody>
          </table>
        </div>
      ) : <EmptyState title="变更登记册还是空的">客户提出范围、时间、交付件的改动时，在任何页面点“记为变更”就进这里。</EmptyState>}
      {formal.map((o) => (
        <ClientFileBench key={o.id} code={code} kind="change_order" title={`变更单（${o.reg_code}）`} fileRef={o.id}
          onExport={() => api.exportChangeOrder(code, o.id)} />))}
      {judge && <Judge code={code} o={judge} onClose={() => setJudge(null)} onDone={() => { setJudge(null); load(); notifyTodos(); }} />}
      {view && <Impact code={code} o={view} onClose={() => setView(null)} />}
      {adding && <ChangeDialog code={code} origin="变更登记册" onClose={() => setAdding(false)} onDone={(m) => { setMsg(m); load(); }} />}
    </section>
  );
}
