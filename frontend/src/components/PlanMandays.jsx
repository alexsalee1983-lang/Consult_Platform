// issue 1229 ③（54-v4 P.plan / CUST / M6.sched）：交付管理 › 计划的“客户侧安排”页签与“调整计划”弹框。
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

// issue 1373（54-v4 CUST）：客户侧要做的事按部门 × 周（小时，颜色越深越忙，超约定每周小时红框）+ Agent 调整建议 + 会前预读说明。
// issue 1465：按后端真实字段（app/project/client_side.view）展示：limit、depts{weeks, rows[{dept, cells[{hours, over, items}]}]}、
// suggestions[{task_id, to_week, text}]、prereads[{meeting, date, next, rows[{id, dept, material, minutes, decision, attendees, draft}]}]；
// 项目经理（edit）可改每周小时上限、采纳建议、填 / 删会前预读说明。还没有 depts 时退回旧的按角色 × 周场次表。
const heatCls = (h, over) => `heat h${Math.min(4, Math.ceil(h / 1.5))}${over ? " over" : ""}`;
const EMPTY_PRE = { material: "", minutes: 0, decision: "", attendees: "" };

function PrereadForm({ init, dept, onSave, onCancel }) {
  const [f, setF] = useState({ ...EMPTY_PRE, ...init, dept: init?.dept ?? dept ?? "" });
  const set = (k) => (e) => setF({ ...f, [k]: k === "minutes" ? Number(e.target.value) : e.target.value });
  return (
    <div className="row g6 wrap" role="group" aria-label="编辑预读说明">
      {!init?.dept && <input className="in" aria-label="部门" value={f.dept} onChange={set("dept")} placeholder="部门" />}
      <input className="in f1" aria-label="要读什么" value={f.material} onChange={set("material")} maxLength={200} placeholder="如：报告第 3、4 章" />
      <input className="in" type="number" min="0" max="600" aria-label="约几分钟" value={f.minutes} onChange={set("minutes")} />
      <input className="in f1" aria-label="会上要做的决定" value={f.decision} onChange={set("decision")} maxLength={200} placeholder="没有就留空（知悉）" />
      <input className="in" aria-label="谁必须到" value={f.attendees} onChange={set("attendees")} maxLength={100} />
      <button type="button" className="u-btn pri sm" disabled={!f.dept.trim()} onClick={() => onSave(f)}>保存</button>
      <button type="button" className="u-btn sm" onClick={onCancel}>取消</button>
    </div>
  );
}

export function ClientSide({ code, edit = false }) {
  const fn = useCallback(() => api.clientSchedule(code), [code]);
  const { d, failed, load } = useLoad(fn);
  const [msg, setMsg] = useState("");
  const [lim, setLim] = useState("");
  const [editing, setEditing] = useState(null);   // `${meeting}|${dept}`，或 `${meeting}|+` 表示新加一个部门
  if (failed) return <LoadFail what="客户侧安排" onRetry={load} />;
  if (!d) return <Loading />;
  const limit = d.limit ?? 4;
  const run = (p, ok) => p.then(() => { setMsg(ok); setEditing(null); load(); }, (e) => setMsg(e?.message || "没有保存"));
  const adopt = (s) => run(api.adoptClientSuggestion(code, s.task_id, s.to_week), "已按建议调整，变更后的安排会出现在下一次会前预读里");
  const saveLimit = () => run(api.setClientLimit(code, Number(lim)), `已把每周上限改为 ${Number(lim)} 小时`);
  const savePre = (meeting, f) => run(api.putClientPreread(code, { meeting, dept: f.dept.trim(), material: f.material,
    minutes: f.minutes || 0, decision: f.decision, attendees: f.attendees }), "已保存预读说明");
  const delPre = (r) => run(api.deleteClientPreread(code, r.id), `已删除 ${r.dept} 的预读说明`);
  if (!d.depts) return (
    <section className="pnl pad" aria-label="客户侧安排">
      <div className="row"><b>客户侧安排（按角色 × 周）</b><span className="sub">{d.note}</span></div>
      {d.rows?.length ? (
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
  const { weeks = [], rows = [] } = d.depts;
  return (
    <>
      <section className="pnl pad" aria-label="客户侧安排">
        <div className="row"><b>客户侧要做的事 · 按部门 × 周</b><span className="f1" />
          <span className="sub">单位：小时（估）· 颜色越深越忙，红框 = 超过约定每周 {limit} 小时</span></div>
        {edit && (
          <div className="row g6 mt8" aria-label="每周小时上限">
            <span className="sub">启动会约定每部门每周不超过</span>
            <input className="in" type="number" min="0.5" max="40" step="0.5" aria-label="每周小时上限" value={lim}
              placeholder={String(limit)} onChange={(e) => setLim(e.target.value)} />
            <span className="sub">小时</span>
            <button type="button" className="u-btn sm" disabled={!(Number(lim) > 0)} onClick={saveLimit}>保存上限</button>
          </div>
        )}
        {rows.length ? (
          <div className="tbl-wrap">
            <table className="tbl" aria-label="客户侧热力">
              <thead><tr><th>部门</th>{weeks.map((w) => <th key={w}>{w.slice(5)} 周</th>)}</tr></thead>
              <tbody>{rows.map((r) => (
                <tr key={r.dept}><td>{r.dept}</td>
                  {r.cells.map((c, i) => <td key={i}>{c.hours ? <div className={heatCls(c.hours, c.over)}>{c.hours}
                    {c.items?.length ? ` · ${c.items.map((x) => x.label).join("、")}` : ""}</div> : "—"}</td>)}
                </tr>))}
              </tbody>
            </table></div>
        ) : <div className="sub">客户侧事项还没排；访谈日程、资料清单、会议排好后这里按周排开。</div>}
        {(d.suggestions || []).map((s) => (
          <div key={`${s.task_id}${s.to_week}`} className="blocked row g8 mt8" aria-label="调整建议">
            <span className="f1">{s.text}</span>
            {edit && <button type="button" className="u-btn sm" onClick={() => adopt(s)}>按建议调整</button>}
          </div>
        ))}
        {msg && <div className="sub" role="status">{msg}</div>}
      </section>
      {(d.prereads || []).filter((m) => m.rows.length || edit).map((m) => (
        <section key={`${m.meeting}${m.date}`} className="pnl pad mt12" aria-label="会前预读说明">
          <b>会前预读说明（{m.meeting}{m.date ? ` ${m.date.slice(5)}` : ""} · 按部门自动生成，随会议通知由你发出）</b>
          <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>部门</th><th>要读什么</th><th>约几分钟</th><th>会上要做的决定</th><th>谁必须到</th>{edit && <th>操作</th>}</tr></thead>
              <tbody>{m.rows.map((r) => (editing === `${m.meeting}|${r.dept}` ? (
                <tr key={r.dept}><td>{r.dept}</td><td colSpan={edit ? 5 : 4}>
                  <PrereadForm init={r} onSave={(f) => savePre(m.meeting, f)} onCancel={() => setEditing(null)} /></td></tr>
              ) : (
                <tr key={r.dept}><td>{r.dept}{r.draft ? <span className="u-chip c-n">待填</span> : null}</td>
                  <td>{r.material || "—"}</td><td>{r.minutes ? `${r.minutes} 分钟` : "—"}</td>
                  <td>{r.decision || "—（知悉）"}</td><td>{r.attendees || "—"}</td>
                  {edit && <td>
                    <button type="button" className="u-btn sm" onClick={() => setEditing(`${m.meeting}|${r.dept}`)}>{r.draft ? "填写" : "修改"}</button>
                    {r.id != null && <button type="button" className="u-btn sm" onClick={() => delPre(r)}>删除</button>}</td>}
                </tr>)))}
              </tbody>
            </table></div>
          {edit && (editing === `${m.meeting}|+`
            ? <PrereadForm onSave={(f) => savePre(m.meeting, f)} onCancel={() => setEditing(null)} />
            : <button type="button" className="u-btn sm mt8" onClick={() => setEditing(`${m.meeting}|+`)}>加一个部门</button>)}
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
