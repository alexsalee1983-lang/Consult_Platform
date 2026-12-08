// 四期 A35③：按组件改稿——Word 报告 / PPT 汇报 / Excel 发现表单独切换，同源数据（规则在 app/project/component_edit.py）。
// PPT 先选页（标需更新 / 人工定稿）再选元素；Excel 按行选发现。这里只放人要做的事。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import PptReturn from "./PptReturn.jsx";
import { onEnter } from "./kit.jsx";
import { delivName } from "../delivNames.js";   // 六期 #920：界面只写中文名

export const COMPONENTS = [["word", "Word 报告"], ["pptx", "PPT 汇报"], ["xlsx", "Excel 发现表"]];
const STATUS_CLS = { 需更新: "c-a", 人工定稿: "c-g" };
const KIND_NAME = { title: "标题", point: "要点", chart: "图表", footnote: "脚注", notes: "讲稿" };

export function ComponentSwitch({ value, onChange }) {
  return (
    <div role="tablist" aria-label="组件切换" style={{ display: "flex", gap: 6, marginBottom: 10, flexWrap: "wrap" }}>
      {COMPONENTS.map(([k, name]) => (
        <button key={k} type="button" role="tab" aria-selected={value === k} className={`btn sm${value === k ? " on" : ""}`}
          onClick={() => onChange(k)}>{name}</button>
      ))}
      <span className="sub" style={{ alignSelf: "center" }}>三个组件同一份数据；先点组件，再在组件里选要改的位置</span>
    </div>
  );
}

function useLoad(fn) {
  const [data, setData] = useState(null);
  const [err, setErr] = useState("");
  const load = useCallback(() => fn().then((x) => { setData(x); setErr(""); }).catch((e) => setErr(e.message || "加载失败")), [fn]);
  useEffect(() => { load(); }, [load]);
  return [data, load, err, setErr];
}

const row = { display: "flex", gap: 6, marginTop: 8, flexWrap: "wrap", alignItems: "center" };

export function SlideEditor({ code, dcode, editable, onChanged }) {
  const fetchPages = useCallback(() => api.slidePages(code, dcode), [code, dcode]);
  const [data, load, err, setErr] = useLoad(fetchPages);
  const [no, setNo] = useState(1);
  const [el, setEl] = useState(null);
  const [text, setText] = useState("");
  const [msg, setMsg] = useState("");
  if (!data) return <div className="pnl pad sub">{err || "加载中…"}</div>;
  if (!data.pages.length) return <div className="pnl pad sub">这份交付件还没有正文，生成后再按页改。</div>;
  const page = data.pages.find((p) => p.no === no) || data.pages[0];
  const act = async (body) => {
    try {
      const r = await api.pageAction(code, dcode, page.no, body);
      setMsg(`已改：第 ${r.seq} 章生成第 ${r.version} 版，标人工定稿；${r.hint}`);
      setEl(null); setErr("");
      await load(); onChanged?.();
    } catch (e) { setErr(e.message || "没有改成"); }
  };
  const textEl = el && (el.kind === "title" || el.kind === "point");
  return (
    <section className="pnl pad" aria-label="PPT 汇报">
      <div className="sub">改 PPT：① 左边点哪一页 → ② 点页上要改的元素（标题、要点、图表），或用整页动作 → ③ 按选中对象改。</div>
      <div style={{ display: "grid", gridTemplateColumns: "200px 1fr", gap: 12, marginTop: 8 }}>
        <ul className="lst" aria-label="页缩略图">
          {data.pages.map((p) => (
            <li key={p.no}>
              <button type="button" className={`btn sm${p.no === page.no ? " on" : ""}`} style={{ textAlign: "left", width: "100%" }}
                onClick={() => { setNo(p.no); setEl(null); setMsg(""); setErr(""); }}>
                {p.no}. {p.title} {p.status && <span className={`chip ${STATUS_CLS[p.status] || ""}`}>{p.status}</span>}
              </button>
            </li>
          ))}
        </ul>
        <div style={{ minWidth: 0 }}>
          <div aria-label="当前页" className="paper slide">
            {page.elements.map((e) => (
              <button key={`${e.kind}-${e.index}`} type="button" className={`btn sm${el && el.kind === e.kind && el.index === e.index ? " on" : ""}`}
                style={{ display: "block", textAlign: "left", width: "100%", marginBottom: 4 }}
                onClick={() => { setEl(e); setText(e.text); setMsg(""); setErr(""); }}>
                <span className="chip">{KIND_NAME[e.kind]}</span> {e.text}
              </button>
            ))}
          </div>
          {editable && textEl && (
            <div style={row}>
              <input aria-label="改后的文字" value={text} onChange={(e) => setText(e.target.value)} style={{ flex: 1, minWidth: 160 }} />
              <button type="button" className="btn sm" onClick={() => act({ action: "edit", element: el.kind, index: el.index, text })}>改这一处</button>
            </div>
          )}
          {el && el.kind === "chart" && <div className="sub" style={{ marginTop: 8 }}>{el.hint}；切到“Excel 发现表”改对应的发现。</div>}
          {el && (el.kind === "footnote" || el.kind === "notes") && <div className="sub" style={{ marginTop: 8 }}>脚注和讲稿随正文生成，在 Word 报告里改或补来源。</div>}
          {editable && (
            <div style={row} aria-label="整页动作">
              <button type="button" className="btn sm" onClick={() => act({ action: "move", dir: -1 })}>上移</button>
              <button type="button" className="btn sm" onClick={() => act({ action: "move", dir: 1 })}>下移</button>
              <button type="button" className="btn sm" onClick={() => act({ action: "split" })}>拆页</button>
              <button type="button" className="btn sm" onClick={() => act({ action: "merge" })}>与下一页合并</button>
              <button type="button" className="btn sm" onClick={() => act({ action: "delete" })}>删除本页</button>
              <span className="sub">整页重写：切回 Word 报告，选中这一页的文字用“几种改法”。</span>
            </div>
          )}
          {msg && <div className="sub" style={{ marginTop: 6 }}>{msg}</div>}
          {err && <div className="note-amber" style={{ marginTop: 6 }}>{err}</div>}
        </div>
      </div>
      {editable && <PptReturn code={code} dcode={dcode} onChanged={() => { load(); onChanged?.(); }} />}
    </section>
  );
}

export function FindingTable({ code, editable, onChanged }) {
  const fetchRows = useCallback(() => api.findingRows(code), [code]);
  const [data, load, err, setErr] = useLoad(fetchRows);
  const [fid, setFid] = useState("");
  const [pr, setPr] = useState("");
  const [reason, setReason] = useState("");
  const [cur, setCur] = useState("");
  const [into, setInto] = useState("");
  const [msg, setMsg] = useState("");
  if (!data) return <div className="pnl pad sub">{err || "加载中…"}</div>;
  const sel = data.rows.find((r) => r.fid === fid);
  const pick = (r) => { setFid(r.fid); setPr(r.priority); setCur(r.current); setReason(""); setInto(""); setMsg(""); setErr(""); };
  const act = async (body) => {
    try {
      const r = await api.findingAction(code, fid, body);
      const where = r.synced.map((s) => `${delivName(s.deliverable)} 第 ${s.seq} 章`).join("、");
      setMsg(where ? `已改，同步到 ${where}（Word 与 PPT 同源）` : "已改（Word / PPT 里没有对应的行）");
      setErr("");
      if (body.action === "merge" || body.action === "reject") setFid("");
      await load(); onChanged?.();
    } catch (e) { setErr(e.message || "没有改成"); }
  };
  return (
    <section className="pnl pad" aria-label="Excel 发现表">
      <div className="sub">改 Excel：点一行选中这条发现；改优先级、现状或合并、驳回会同步 Word 报告和 PPT 对应位置。</div>
      <div className="tbl-wrap">
      <table className="tbl" style={{ marginTop: 8 }}>
        <thead><tr><th>编号</th><th>能力域</th><th>发现</th><th>优先级</th><th>在哪</th></tr></thead>
        <tbody>
          {data.rows.map((r) => (
            <tr key={r.fid} aria-selected={r.fid === fid} onClick={() => pick(r)} tabIndex={0} onKeyDown={onEnter(() => pick(r))}
              style={{ cursor: "pointer", background: r.fid === fid ? "var(--cyan-d)" : undefined }}>
              <td className="mono">{r.fid}</td><td>{r.domain}</td><td>{r.current || r.item}</td><td>{r.priority}</td>
              <td className="sub">{r.places.map((p) => `${delivName(p.deliverable)} 第 ${p.seq} 章 · PPT 第 ${p.pages.join("、")} 页`).join("；") || "—"}</td>
            </tr>
          ))}
          {data.rows.length === 0 && <tr><td colSpan={5} className="sub">还没有发现。</td></tr>}
        </tbody>
      </table>
      </div>
      {sel && !sel.editable && <div className="sub" style={{ marginTop: 8 }}>{sel.fid} 已签署，不能再改；整改进展用状态推进。</div>}
      {sel && sel.editable && editable && (
        <div aria-label="行上改法">
          <div style={row}>
            <select aria-label="优先级" value={pr} onChange={(e) => setPr(e.target.value)}>
              {data.priorities.map((x) => <option key={x} value={x}>{x}</option>)}
            </select>
            <input aria-label="改优先级的理由" placeholder="改优先级须写理由" value={reason} onChange={(e) => setReason(e.target.value)} style={{ flex: 1, minWidth: 160 }} />
            <button type="button" className="btn sm" disabled={!pr || reason.trim().length < 4}
              onClick={() => act({ action: "priority", priority: pr, reason })}>改优先级</button>
          </div>
          <div style={row}>
            <input aria-label="现状" value={cur} onChange={(e) => setCur(e.target.value)} style={{ flex: 1, minWidth: 160 }} />
            <button type="button" className="btn sm" onClick={() => act({ action: "edit", fields: { current: cur } })}>保存现状</button>
          </div>
          <div style={row}>
            <select aria-label="合并到" value={into} onChange={(e) => setInto(e.target.value)}>
              <option value="">合并到…</option>
              {data.rows.filter((r) => r.fid !== fid && r.editable).map((r) => <option key={r.fid} value={r.fid}>{r.fid}</option>)}
            </select>
            <button type="button" className="btn sm" disabled={!into} onClick={() => act({ action: "merge", into })}>合并</button>
            <button type="button" className="btn sm" onClick={() => act({ action: "reject" })}>驳回（不算发现）</button>
          </div>
        </div>
      )}
      {msg && <div className="sub" style={{ marginTop: 6 }}>{msg}</div>}
      {err && <div className="note-amber" style={{ marginTop: 6 }}>{err}</div>}
    </section>
  );
}
