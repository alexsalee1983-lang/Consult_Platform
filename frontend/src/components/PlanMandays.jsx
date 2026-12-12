// issue 1229 ③（54-v4 P.plan / MANDAY / CUST / M6.sched）：交付管理 › 计划与人日的“人日”“客户侧安排”页签与“调整计划”弹框。
// 人日只看平台内编辑记录估算，以本人确认数为准；调整计划由项目经理保存（版本 +1），超合同工期自动登记变更（迁移 0095）。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { mandayPoints } from "../delivery.js";
import { Loading, LoadFail } from "./common.jsx";
import RelLink from "./RelLink.jsx";

const W = 600, H = 160;

function useLoad(fn) {
  const [d, setD] = useState(null);
  const [failed, setFailed] = useState(false);
  const load = useCallback(() => {
    setFailed(false);
    Promise.resolve().then(fn).then(setD, () => setFailed(true));
  }, [fn]);
  useEffect(load, [load]);
  return { d, failed, load };
}

export function Mandays({ code }) {
  const { user } = useAuth();
  const fn = useCallback(() => api.mandays(code), [code]);
  const { d, failed, load } = useLoad(fn);
  const [val, setVal] = useState("");
  const [msg, setMsg] = useState("");
  if (failed) return <LoadFail what="人日" onRetry={load} />;
  if (!d) return <Loading />;
  const pts = mandayPoints(d.series, Number(d.contract_days), W, H);
  const save = (days) => api.saveManday(code, d.week, Number(days)).then(() => { setMsg("已确认"); load(); }, (e) => setMsg(e?.message || "没有保存"));
  return (
    <div className="desk" aria-label="人日">
      <div className="kpis">
        <div className="pnl pad"><span className="cap">合同</span><span className="kpi-v">{d.contract_days} 人日</span></div>
        <div className="pnl pad"><span className="cap">已用（已确认）</span><span className="kpi-v">{d.used_days} 人日</span></div>
        <div className="pnl pad"><span className="cap">预计完工</span><span className="kpi-v">{d.forecast_days} 人日</span></div>
      </div>
      <section className="pnl pad" aria-label="人日累积">
        <div className="row"><b>人日累积（已确认 / 合同）</b></div>
        {d.series.length ? (
          <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label="人日累积图">
            <line x1={24} x2={W - 24} y1={pts.contractY} y2={pts.contractY} stroke="var(--tx3)" strokeDasharray="4 4" />
            <text x={W - 24} y={pts.contractY - 4} textAnchor="end" fill="var(--tx3)" fontSize="11">合同 {d.contract_days}</text>
            <polyline points={pts.line} fill="none" stroke="var(--cyan)" strokeWidth="2" />
            {d.series.map((p, i) => <circle key={p.week} cx={pts.x(i)} cy={pts.y(Number(p.cum))} r={3} fill="var(--cyan)" />)}
          </svg>
        ) : <div className="sub">还没有确认过的人日，确认后这里画累积线。</div>}
        <div className="sub">{d.conclusion}</div>
        {d.deviation && (   // issue 1298：实际与计划人日差超过 0.5 天，项目经理“我的任务”另有提醒卡
          <div className={d.deviation.over ? "c-a" : "sub"} aria-label="人日偏差">{d.deviation.text}</div>
        )}
      </section>
      <section className="pnl pad" aria-label="本周人日">
        <div className="row"><b>本周（{d.week} 起）人日：平台估算，本人确认</b></div>
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>人员</th><th>估算</th><th>估算依据（只用平台内记录）</th><th>确认</th><th>状态</th></tr></thead>
            <tbody>{d.rows.map((r) => (
              <tr key={r.username}>
                <td>{r.username}</td><td>{r.estimated}</td><td>{r.basis}</td>
                <td>{r.username === user?.username ? (
                  <span className="row g6">
                    <input className="in" type="number" min="0" max="7" step="0.5" aria-label="本周人日" value={val}
                      placeholder={String(r.confirmed ?? r.estimated)} onChange={(e) => setVal(e.target.value)} />
                    <button className="btn sm" onClick={() => save(val === "" ? (r.confirmed ?? r.estimated) : val)}>确认</button>
                  </span>) : (r.confirmed ?? "—")}</td>
                <td><span className={`chip ${r.status === "confirmed" ? "c-g" : r.status === "pending" ? "c-a" : "c-n"}`}>{r.status_name}</span></td>
              </tr>))}
            </tbody>
          </table></div>
        {msg && <div className="sub">{msg}</div>}
        <div className="sub">{d.note}。实际人日流向驾驶舱“商务与资源”、复盘的估算偏差。</div>
        <div className="row g6"><RelLink to={`/project/${encodeURIComponent(code)}/change`}>超出部分记为变更</RelLink></div>
      </section>
    </div>
  );
}

export function ClientSide({ code }) {
  const fn = useCallback(() => api.clientSchedule(code), [code]);
  const { d, failed, load } = useLoad(fn);
  if (failed) return <LoadFail what="客户侧安排" onRetry={load} />;
  if (!d) return <Loading />;
  return (
    <section className="pnl pad" aria-label="客户侧安排">
      <div className="row"><b>客户侧安排（按角色 × 周）</b><span className="sub">{d.note}</span></div>
      {d.rows.length ? (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>客户角色</th>{d.weeks.map((w) => <th key={w}>{w.slice(5)} 周</th>)}<th>提示</th></tr></thead>
            <tbody>{d.rows.map((r) => (
              <tr key={r.role}><td>{r.role}</td>
                {r.counts.map((n, i) => <td key={i}><span className={`chip ${n >= d.overload_at ? "c-r" : n ? "c-c" : "c-n"}`}>{n}</span></td>)}
                <td>{r.overload ? <span className="chip c-r">超负荷</span> : "—"}</td></tr>))}
            </tbody>
          </table></div>
      ) : <div className="sub">访谈日程还没排；在 访谈准备 › 日程 排好后这里按周排开。</div>}
    </section>
  );
}

// M6.sched：调整计划 / 日程弹框（项目经理）
export function AdjustPlan({ code, edit = true, onSaved }) {
  const fn = useCallback(() => api.planVersions(code), [code]);
  const { d, load } = useLoad(fn);
  const [open, setOpen] = useState(false);
  const [f, setF] = useState({ summary: "", shift_days: 0, end_shift_days: 0, client_meeting: false });
  const [msg, setMsg] = useState("");
  const set = (k) => (e) => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.type === "number" ? Number(e.target.value) : e.target.value });
  const save = () => api.adjustPlan(code, f).then((v) => {
    setMsg(`已保存 v${v.version}${v.needs_client ? "，影响客户会议，需客户确认" : ""}${v.change_order ? `；超合同工期，已登记变更 ${v.change_order.reg_code}` : ""}`);
    setOpen(false); load(); onSaved?.();
  }, (e) => setMsg(e?.message || "没有保存"));
  return (
    <div aria-label="调整计划">
      <div className="row g6">
        <span className="sub">计划 v{d?.current ?? 1}{d?.adjust_days ? ` · 结项累计推迟 ${d.adjust_days} 天` : ""}</span>
        {edit && <button className="btnp sm" onClick={() => { setMsg(""); setOpen(true); }}>调整计划</button>}
        {msg && <span className="sub">{msg}</span>}
      </div>
      {open && (
        <div className="pnl pad" role="dialog" aria-label="调整计划 / 日程">
          <b>调整计划 / 日程</b>
          <label className="sub">调整说明<input className="in" aria-label="调整说明" value={f.summary} onChange={set("summary")} placeholder="如：现场访谈延长 3 天" /></label>
          <label className="sub">影响天数<input className="in" type="number" aria-label="影响天数" value={f.shift_days} onChange={set("shift_days")} /></label>
          <label className="sub">结项推迟天数<input className="in" type="number" min="0" aria-label="结项推迟天数" value={f.end_shift_days} onChange={set("end_shift_days")} /></label>
          <label className="sub"><input type="checkbox" aria-label="改动客户会议" checked={f.client_meeting} onChange={set("client_meeting")} /> 改动客户会议日期</label>
          <div className="sub">客户会议日期不变 → 项目经理可直接定；改动客户会议 → 需客户确认；超合同工期 → 自动登记变更。</div>
          <div className="row g6"><span className="sp" />
            <button className="btn sm" onClick={() => setOpen(false)}>取消</button>
            <button className="btnp sm" onClick={save} disabled={!f.summary.trim()}>保存（版本 +1，通知相关人）</button>
          </div>
        </div>
      )}
      {d?.items?.length > 0 && (
        <details><summary>计划版本（{d.items.length} 次调整）</summary>
          <ul className="lst">{d.items.map((v) => (
            <li key={v.version}>v{v.version} · {v.summary}
              <span className="sub">{v.end_shift_days ? ` · 结项推迟 ${v.end_shift_days} 天` : ""}{v.needs_client ? " · 需客户确认" : ""}{v.change_order ? ` · 变更 ${v.change_order.reg_code}` : ""}</span></li>))}
          </ul>
        </details>
      )}
    </div>
  );
}

// 异常处理：迟签 / 拒签行的处置（生成提醒文本、改约定日期、登记拒签）
const ROUTES = [["content", "内容问题 → 交付件批注"], ["scope", "范围问题 → 变更"], ["time", "时间问题 → 调整计划"]];
export function SignActions({ code, dcode, onDone }) {
  const [mode, setMode] = useState("");
  const [text, setText] = useState("");
  const [due, setDue] = useState("");
  const [route, setRoute] = useState("content");
  const [reason, setReason] = useState("");
  const [msg, setMsg] = useState("");
  if (!dcode) return null;
  const fail = (e) => setMsg(e?.message || "没有保存");
  const remind = () => api.signoffReminder(code, dcode).then((r) => { setText(r.text); setMode("remind"); }, fail);
  const saveDue = () => api.setSignoff(code, dcode, { due }).then(() => { setMsg("已改约定日期"); setMode(""); onDone?.(); }, fail);
  const refuse = () => api.setSignoff(code, dcode, { refused: true, route, reason }).then((r) => {
    setMsg(`已登记拒签：${r.route_name}${r.change_order ? `，变更 ${r.change_order.reg_code}` : ""}`); setMode(""); onDone?.();
  }, fail);
  return (
    <div className="desk">
      <div className="row g6">
        <button className="btn sm" onClick={remind}>生成提醒文本</button>
        <button className="btn sm" onClick={() => setMode("due")}>改约定日期</button>
        <button className="btn sm" onClick={() => setMode("refuse")}>登记拒签</button>
        {msg && <span className="sub">{msg}</span>}
      </div>
      {mode === "remind" && (
        <div aria-label="迟签提醒">
          <div className="sub">平台只生成文本，由你发出。</div>
          <textarea className="in" rows={4} aria-label="提醒文本" value={text} onChange={(e) => setText(e.target.value)} />
          <button className="btn sm" onClick={() => { navigator.clipboard?.writeText(text); setMsg("已复制"); }}>复制</button>
        </div>
      )}
      {mode === "due" && (
        <div className="row g6"><input className="in" type="date" aria-label="约定签回日期" value={due} onChange={(e) => setDue(e.target.value)} />
          <button className="btnp sm" disabled={!due} onClick={saveDue}>保存</button></div>
      )}
      {mode === "refuse" && (
        <div aria-label="登记拒签">
          <select className="in" aria-label="分流" value={route} onChange={(e) => setRoute(e.target.value)}>
            {ROUTES.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select>
          <textarea className="in" rows={2} aria-label="拒签原因" value={reason} placeholder="客户写的不同意原因" onChange={(e) => setReason(e.target.value)} />
          <button className="btnp sm" disabled={!reason.trim()} onClick={refuse}>登记</button>
        </div>
      )}
    </div>
  );
}
