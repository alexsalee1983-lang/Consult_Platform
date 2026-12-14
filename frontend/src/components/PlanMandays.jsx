// issue 1229 ③（54-v4 P.plan / CUST / M6.sched）：交付管理 › 计划与人日的“客户侧安排”页签与“调整计划”弹框。
// issue 1333：“人日”页签下线（工时不统计、不展示）；调整计划由项目经理保存（版本 +1），超合同工期自动登记变更（迁移 0095）。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { Loading, LoadFail } from "./common.jsx";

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

// issue 1373（54-v4 CUST）：客户侧要做的事按部门 × 周（小时，颜色越深越忙，超约定每周小时红框）+ Agent 调整建议（按建议调整）+ 会前预读说明。
// 后端字段（issue 1372）：depts[{dept, contact, cells[{hours, what}]}]、hours_limit、suggestion{text}、prereads[{meeting, date, rows[{dept, read, decide, attend}]}]；
// 还没有 depts 时退回旧的按角色 × 周场次表。
const heatCls = (h, limit) => `heat h${Math.min(4, Math.ceil(h / 1.5))}${h > limit ? " over" : ""}`;
export function ClientSide({ code }) {
  const fn = useCallback(() => api.clientSchedule(code), [code]);
  const { d, failed, load } = useLoad(fn);
  const [msg, setMsg] = useState("");
  if (failed) return <LoadFail what="客户侧安排" onRetry={load} />;
  if (!d) return <Loading />;
  const limit = d.hours_limit ?? 4;
  const adopt = () => api.applyClientSuggestion(code).then(() => { setMsg("已按建议调整，变更后的安排会出现在下一次会前预读里"); load(); },
    (e) => setMsg(e?.message || "没有调整"));
  if (!d.depts) return (
    <section className="pnl pad" aria-label="客户侧安排">
      <div className="row"><b>客户侧安排（按角色 × 周）</b><span className="sub">{d.note}</span></div>
      {d.rows.length ? (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>客户角色</th>{d.weeks.map((w) => <th key={w}>{w.slice(5)} 周</th>)}<th>提示</th></tr></thead>
            <tbody>{d.rows.map((r) => (
              <tr key={r.role}><td>{r.role}</td>
                {r.counts.map((n, i) => <td key={i}><span className={`u-chip ${n >= d.overload_at ? "c-r" : n ? "c-c" : "c-n"}`}>{n}</span></td>)}
                <td>{r.overload ? <span className="u-chip c-r">超负荷</span> : "—"}</td></tr>))}
            </tbody>
          </table></div>
      ) : <div className="sub">访谈日程还没排；在 访谈准备 › 日程 排好后这里按周排开。</div>}
    </section>
  );
  return (
    <>
      <section className="pnl pad" aria-label="客户侧安排">
        <div className="row"><b>客户侧要做的事 · 按部门 × 周</b><span className="f1" />
          <span className="sub">单位：小时（估）· 颜色越深越忙，红框 = 超过约定每周 {limit} 小时</span></div>
        {d.depts.length ? (
          <div className="tbl-wrap">
            <table className="tbl" aria-label="客户侧热力">
              <thead><tr><th>部门</th>{d.weeks.map((w) => <th key={w}>{w.slice(5)} 周</th>)}</tr></thead>
              <tbody>{d.depts.map((r) => (
                <tr key={r.dept}><td>{r.dept}{r.contact ? <span className="sub">（对接人 {r.contact}）</span> : null}</td>
                  {r.cells.map((c, i) => <td key={i}>{c.hours ? <div className={heatCls(c.hours, limit)}>{c.hours}{c.what ? ` · ${c.what}` : ""}</div> : "—"}</td>)}
                </tr>))}
              </tbody>
            </table></div>
        ) : <div className="sub">客户侧事项还没排；访谈日程、资料清单、会议排好后这里按周排开。</div>}
        {d.suggestion && (
          <div className="blocked row g8 mt8" aria-label="调整建议">
            <span className="f1">{d.suggestion.text}</span>
            <button type="button" className="u-btn sm" onClick={adopt}>按建议调整</button>
          </div>
        )}
        {msg && <div className="sub" role="status">{msg}</div>}
      </section>
      {(d.prereads || []).map((m) => (
        <section key={`${m.meeting}${m.date}`} className="pnl pad mt12" aria-label="会前预读说明">
          <b>会前预读说明（{m.meeting} {m.date.slice(5)} · 按部门自动生成，随会议通知由你发出）</b>
          <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>部门</th><th>要读什么</th><th>会上要做的决定</th><th>谁必须到</th></tr></thead>
              <tbody>{m.rows.map((r) => <tr key={r.dept}><td>{r.dept}</td><td>{r.read}</td><td>{r.decide || "—（知悉）"}</td><td>{r.attend}</td></tr>)}</tbody>
            </table></div>
          <div className="sub">预读只说清“读什么、要决定什么、谁到场”，正文不重复；平台不代发邮件。</div>
        </section>
      ))}
    </>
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
        {edit && <button className="u-btn pri sm" onClick={() => { setMsg(""); setOpen(true); }}>调整计划</button>}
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
            <button className="u-btn sm" onClick={() => setOpen(false)}>取消</button>
            <button className="u-btn pri sm" onClick={save} disabled={!f.summary.trim()}>保存（版本 +1，通知相关人）</button>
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
        <button className="u-btn sm" onClick={remind}>生成提醒文本</button>
        <button className="u-btn sm" onClick={() => setMode("due")}>改约定日期</button>
        <button className="u-btn sm" onClick={() => setMode("refuse")}>登记拒签</button>
        {msg && <span className="sub">{msg}</span>}
      </div>
      {mode === "remind" && (
        <div aria-label="迟签提醒">
          <div className="sub">平台只生成文本，由你发出。</div>
          <textarea className="in" rows={4} aria-label="提醒文本" value={text} onChange={(e) => setText(e.target.value)} />
          <button className="u-btn sm" onClick={() => { navigator.clipboard?.writeText(text); setMsg("已复制"); }}>复制</button>
        </div>
      )}
      {mode === "due" && (
        <div className="row g6"><input className="in" type="date" aria-label="约定签回日期" value={due} onChange={(e) => setDue(e.target.value)} />
          <button className="u-btn pri sm" disabled={!due} onClick={saveDue}>保存</button></div>
      )}
      {mode === "refuse" && (
        <div aria-label="登记拒签">
          <select className="in" aria-label="分流" value={route} onChange={(e) => setRoute(e.target.value)}>
            {ROUTES.map(([k, n]) => <option key={k} value={k}>{n}</option>)}</select>
          <textarea className="in" rows={2} aria-label="拒签原因" value={reason} placeholder="客户写的不同意原因" onChange={(e) => setReason(e.target.value)} />
          <button className="u-btn pri sm" disabled={!reason.trim()} onClick={refuse}>登记</button>
        </div>
      )}
    </div>
  );
}
