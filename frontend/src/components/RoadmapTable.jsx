// 六期 A245：路线图 A + C（总成 v3.5 第 5.14.3 节，演示 v10 p59-plan-pack）。
// 表格是编辑处、甘特是只读预览：改阶段、起止季度、前置依赖、牵头部门、对应差距、来源决策卡、优先级，勾选行整体前移 / 后移一季；
// 甘特随草稿实时刷新、冲突标红，只允许按季度吸附的小幅拖动（等于改起始季度）。“排程”由程序按节奏模板与约束排（可复现），
// 先出原 / 新对照，接受才写回；“恢复 Agent 起草版”取最近一份 Agent 起草的排期。颜色只用 theme.css 令牌，图形用 SVG 属性。
import { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { EmptyState } from "./kit.jsx";
import { PHASES, QUARTERS, applyEdit, conflicts, diffEdits, shiftRows } from "../roadmapEdit.js";

const PHASE_FILL = { 短期: "var(--cyan)", 中期: "var(--tx2)", 长期: "var(--tx3)" };
const LW = 230, QW = 60, RH = 26, TOP = 20;
const QS = Array.from({ length: QUARTERS }, (_, i) => i + 1);

function Gantt({ rows, bad, onDrag }) {
  const svg = useRef(null);
  const drag = useRef(null);
  const h = TOP + rows.length * RH + 8;
  const vx = (e) => {
    const b = svg.current.getBoundingClientRect();
    return ((e.clientX - b.left) * (LW + QUARTERS * QW)) / (b.width || 1);
  };
  const down = (e, r) => { drag.current = { id: r.id, x: vx(e), q0: r.start_q }; e.preventDefault(); };
  const move = (e) => {
    const d = drag.current;
    if (!d) return;
    const q = Math.max(1, Math.min(QUARTERS, d.q0 + Math.round((vx(e) - d.x) / QW)));
    onDrag(d.id, q);
  };
  return (
    <svg ref={svg} role="img" aria-label="路线图甘特预览" width="100%" viewBox={`0 0 ${LW + QUARTERS * QW} ${h}`}
      onMouseMove={move} onMouseUp={() => { drag.current = null; }} onMouseLeave={() => { drag.current = null; }}>
      {QS.map((q) => (
        <g key={q}>
          <line x1={LW + (q - 1) * QW} y1={14} x2={LW + (q - 1) * QW} y2={h} stroke="var(--ln)" />
          <text x={LW + (q - 1) * QW + 4} y={11} fontSize="10" fill="var(--tx3)">Q{q}</text>
        </g>
      ))}
      {rows.map((r, i) => {
        const y = TOP + i * RH;
        const red = !!bad[r.id];
        const w = Math.max(12, Math.min(r.quarters, QUARTERS - r.start_q + 1) * QW - 6);
        return (
          <g key={r.id} data-row={r.id}>
            <text x={0} y={y + 14} fontSize="11" fill={red ? "var(--crim)" : "var(--tx2)"}>{r.id} {r.title.slice(0, 14)}</text>
            {r.depends.map((d) => {
              const k = rows.findIndex((x) => x.id === d);
              if (k < 0) return null;
              const x1 = LW + rows[k].start_q * QW - QW / 2, y1 = TOP + k * RH + 10, x2 = LW + (r.start_q - 1) * QW;
              return <path key={d} d={`M${x1} ${y1} C${x1 + 12} ${y1} ${x2 - 12} ${y + 10} ${x2} ${y + 10}`} fill="none"
                stroke={red ? "var(--crim)" : "var(--tx3)"} />;
            })}
            <rect data-bar={r.id} x={LW + (r.start_q - 1) * QW + 3} y={y} width={w} height={18} rx={4}
              fill={PHASE_FILL[r.phase] || "var(--tx3)"} stroke={red ? "var(--crim)" : "none"} strokeWidth={2}
              cursor="ew-resize" onMouseDown={(e) => down(e, r)}>
              <title>{`${r.id} 第 ${r.start_q}～${r.start_q + r.quarters - 1} 季度${red ? "：" + bad[r.id].join("；") : ""}`}</title>
            </rect>
          </g>
        );
      })}
    </svg>
  );
}

function Multi({ label, value, options, onChange }) {
  return (
    <select multiple aria-label={label} value={value} size={Math.min(3, Math.max(2, options.length))}
      onChange={(e) => onChange([...e.target.selectedOptions].map((o) => o.value))}>
      {options.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
    </select>
  );
}

function Schedule({ code, t, onDone }) {
  const [f, setF] = useState({ template: t.default_template, budget_years: 3, capacity: 0, deadline_q: 0 });
  const [pv, setPv] = useState(null);
  const [err, setErr] = useState("");
  const set = (k) => (e) => { setF({ ...f, [k]: k === "template" ? e.target.value : +e.target.value }); setPv(null); };
  async function run(accept) {
    setErr("");
    try {
      const r = await api.roadmapSchedule(code, { ...f, accept });
      if (accept) onDone(r, `已按“${f.template}”排程写回，改期 ${r.schedule.changed.length} 项`); else setPv(r);
    } catch (e) { setErr(e.message); }
  }
  const before = pv ? Object.fromEntries(pv.before.map((r) => [r.id, r])) : {};
  return (
    <div className="pnl pad col g8" aria-label="程序排程">
      <div className="row wrap g12">
        <label className="sub">节奏模板 <select value={f.template} onChange={set("template")}>
          {t.templates.map((x) => <option key={x}>{x}</option>)}</select></label>
        <label className="sub">预算年度 <select value={f.budget_years} onChange={set("budget_years")}>
          {[1, 2, 3].map((x) => <option key={x} value={x}>{x} 年</option>)}</select></label>
        <label className="sub">客户人力上限（每季度并行项数，0 不限） <input type="number" min={0} max={50} value={f.capacity}
          onChange={set("capacity")} /></label>
        <label className="sub">法规截止 <select value={f.deadline_q} onChange={set("deadline_q")}>
          <option value={0}>不设</option>{QS.map((q) => <option key={q} value={q}>第 {q} 季度前完成</option>)}</select></label>
        <button className="u-btn sm" onClick={() => run(false)}>排程</button>
      </div>
      {err && <div className="sub tx-r" role="alert">{err}</div>}
      {pv && (
        <>
          <div className="sub" role="status">{pv.explanation}</div>
          {pv.exceptions.map((x) => <div key={x.id + x.kind} className="sub tx-r">例外：{x.text}</div>)}
          <div className="tbl-wrap">
            <table className="u-tbl" aria-label="排程结果对照">
              <thead><tr><th>措施</th><th>原排期</th><th>新排期</th></tr></thead>
              <tbody>
                {pv.after.filter((r) => pv.changed.includes(r.id)).map((r) => (
                  <tr key={r.id}><td>{r.id} {r.title}</td>
                    <td>Q{before[r.id].start_q}～Q{before[r.id].end_q}</td><td>Q{r.start_q}～Q{r.end_q}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          <div className="row g8">
            <button className="u-btn sm pri" disabled={!pv.changed.length} onClick={() => run(true)}>接受排程</button>
            <button className="u-btn sm" onClick={() => setPv(null)}>不接受</button>
          </div>
        </>
      )}
    </div>
  );
}

export default function RoadmapTable({ code, onSaved }) {
  const [t, setT] = useState(null);
  const [rows, setRows] = useState([]);
  const [pick, setPick] = useState([]);
  const [msg, setMsg] = useState("");
  const [sched, setSched] = useState(false);
  const [busy, setBusy] = useState(false);
  const load = (x, note = "") => { setT(x); setRows(x.rows); setPick([]); setMsg(note); };
  useEffect(() => { api.roadmapTable(code).then((x) => load(x)).catch(() => setT(null)); }, [code]);
  if (!t) return null;
  if (!t.rows.length) return <EmptyState title="路线图还没有 Agent 起草版">报告与客户沟通 Agent 起草整改建议路线图后，在这里按表格编辑与排程。</EmptyState>;

  const bad = conflicts(rows);
  const edits = diffEdits(t.rows, rows);
  const edit = (id, field, value) => setRows(rows.map((r) => (r.id === id ? applyEdit(r, field, value) : r)));
  const done = (x, note) => { load(x, note); setSched(false); onSaved?.(); };
  async function act(fn, note) {
    setBusy(true);
    try { done(await fn(), note); } catch (e) { setMsg(`未保存：${e.message}`); } finally { setBusy(false); }
  }
  function shift(d) {
    if (!pick.length) { setMsg("先勾选要平移的行"); return; }
    const r = shiftRows(rows, pick, d);
    setRows(r.rows);
    setMsg(`已${d > 0 ? "后" : "前"}移一季 ${pick.length - r.stuck.length} 行${r.stuck.length ? `；${r.stuck.join("、")} 已到边界未动` : ""}，保存后生效`);
  }
  const ids = rows.map((r) => [r.id, `${r.id} ${r.title}`]);
  const gaps = t.gaps.length ? t.gaps.map((g) => [g.id, `${g.id} ${g.title}`]) : [...new Set(rows.flatMap((r) => r.gaps))].map((g) => [g, g]);
  const nBad = Object.keys(bad).length;
  return (
    <section className="pnl pad col g8" aria-label="路线图表格编辑">
      <div className="sb">
        <span className="cap">路线图甘特 · 预览（在下方表格改，拖动按季度吸附）</span>
        <span className="sub">{PHASES.map(([n, lo, hi]) => `${n} Q${lo}～Q${hi}`).join(" · ")}</span>
        <span className={`sub${nBad ? " tx-r" : ""}`}>{rows.length} 项整改建议{nBad ? ` · ${nBad} 项冲突` : ""}</span>
      </div>
      <Gantt rows={rows} bad={bad} onDrag={(id, q) => setRows((rs) => rs.map((r) => (r.id === id && r.start_q !== q ? applyEdit(r, "start_q", q) : r)))} />
      <div className="sb">
        <h3 className="h3">路线图表格</h3>
        <button className="u-btn sm" onClick={() => shift(-1)}>勾选行前移一季</button>
        <button className="u-btn sm" onClick={() => shift(1)}>勾选行后移一季</button>
        <button className="u-btn sm" title="按节奏模板与约束排程（可复现），先出原 / 新对照，接受才写回" onClick={() => setSched(!sched)}>Agent 排程</button>
        <button className="u-btn sm" disabled={busy || !t.agent_draft} onClick={() => act(() => api.roadmapRestore(code), "已恢复 Agent 起草版")}>恢复 Agent 起草版</button>
        <button className="u-btn sm pri" disabled={busy || !edits.length || nBad > 0}
          onClick={() => act(() => api.roadmapSave(code, { edits }), `已保存 ${edits.length} 行，路线图新版本已生成`)}>保存</button>
        {edits.length > 0 && <button className="u-btn sm" onClick={() => { setRows(t.rows); setMsg("已放弃未保存的修改"); }}>放弃修改</button>}
      </div>
      {msg && <div className="sub" role="status">{msg}</div>}
      {sched && <Schedule code={code} t={t} onDone={done} />}
      <div className="tbl-wrap">
        <table className="u-tbl" aria-label="路线图表格">
          <thead>
            <tr><th><input type="checkbox" aria-label="全选" checked={pick.length === rows.length}
              onChange={(e) => setPick(e.target.checked ? rows.map((r) => r.id) : [])} /></th>
              <th>整改建议</th><th>阶段</th><th>起始季度</th><th>工期（季度）</th><th>前置依赖</th><th>来源决策卡</th>
              <th>牵头部门</th><th>对应差距</th><th>优先级</th></tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className={bad[r.id] ? "tx-r" : undefined}>
                <td><input type="checkbox" aria-label={`勾选 ${r.id}`} checked={pick.includes(r.id)}
                  onChange={(e) => setPick(e.target.checked ? [...pick, r.id] : pick.filter((x) => x !== r.id))} /></td>
                <td><span className="mono">{r.id}</span> {r.title}
                  {bad[r.id] && bad[r.id].map((b) => <div key={b}><span className="u-chip c-r">{b}</span></div>)}</td>
                <td><select aria-label={`${r.id} 阶段`} value={r.phase} onChange={(e) => edit(r.id, "phase", e.target.value)}>
                  {PHASES.map(([n]) => <option key={n}>{n}</option>)}</select></td>
                <td><select aria-label={`${r.id} 起始季度`} value={r.start_q} onChange={(e) => edit(r.id, "start_q", +e.target.value)}>
                  {QS.map((q) => <option key={q} value={q}>Q{q}</option>)}</select></td>
                <td><select aria-label={`${r.id} 工期`} value={r.quarters} onChange={(e) => edit(r.id, "quarters", +e.target.value)}>
                  {QS.map((q) => <option key={q} value={q}>{q}</option>)}</select></td>
                <td><Multi label={`${r.id} 前置依赖`} value={r.depends} options={ids.filter(([v]) => v !== r.id)}
                  onChange={(v) => edit(r.id, "depends", v)} /></td>
                <td><select aria-label={`${r.id} 来源决策卡`} value={r.tradeoff} onChange={(e) => edit(r.id, "tradeoff", e.target.value)}>
                  <option value="">—</option>{t.cards.map((c) => <option key={c.id} value={c.id}>{c.title}</option>)}</select></td>
                <td><input aria-label={`${r.id} 牵头部门`} value={r.owner} onChange={(e) => edit(r.id, "owner", e.target.value)} /></td>
                <td><Multi label={`${r.id} 对应差距`} value={r.gaps} options={gaps} onChange={(v) => edit(r.id, "gaps", v)} /></td>
                <td><select aria-label={`${r.id} 优先级`} value={r.priority} onChange={(e) => edit(r.id, "priority", e.target.value)}>
                  {["高", "中", "低"].map((x) => <option key={x}>{x}</option>)}</select></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
