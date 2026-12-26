import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { optimistic } from "../speed.js";
import { offerUndo } from "../undo.js";
import { LoadFail, Loading, SaveFail } from "./common.jsx";
import ImportPanel from "./ImportPanel.jsx";
import { StatusChip } from "./kit.jsx";

// 六期 #1232（收口 #1204 A108）：现场访谈 › 回收 › 资料 的导入栏。
// 导入回收：拖入多份 → 先过机密级检测 → 按隐藏编号或文件名挂资料清单项；逐份显示归入与结果。
// 授权未签回、严格保护时 refusal 非空，入口灰掉并写原因。逾期项可排催收函（Agent 拟稿），审过后标为待发（平台不外发）。
// issue 1336（示意 54 v4 f-m2-import）：页名“资料回流”；资料清单基线表（清单项 / 提供人 / 截止 / 状态）常显；
// 已入库但没挂上清单项的资料列为“待你确认”，选清单项确认归入（走逐项登记接口：状态已入库 + 资料编号）。
export const RESULT_NAME = { stored: "已入库", blocked: "机密级拦截", duplicate: "重复", rejected: "未收" };
const RESULT_TONE = { stored: "ok", blocked: "danger", duplicate: "muted", rejected: "warn" };

export function detailText(d) {
  if (!d) return "";
  if (typeof d === "string") return d;
  return d.message || d.reason || (Array.isArray(d.categories) ? `命中：${d.categories.join("、")}` : "");
}

function ImportResults({ results }) {
  const n = (k) => results.filter((x) => x.result === k).length;
  return (
    <div className="mt8" aria-label="本次导入结果">
      <div className="cap">本次 {results.length} 份 · 已入库 {n("stored")} · 拦截 {n("blocked")} · 未挂项 {results.filter((x) => !x.item_code).length}</div>
      <div className="tbl-wrap">
        <table className="tbl" aria-label="导入结果">
          <thead><tr><th align="left">文件</th><th align="left">归入</th><th align="left">结果</th></tr></thead>
          <tbody>
            {results.map((x, i) => (
              <tr key={`${x.filename}-${i}`}>
                <td className="mono">{x.filename}</td>
                <td>{x.item_code ? `${x.item_code} ${x.item_name}` : <span className="sub">未挂清单项</span>}</td>
                <td><StatusChip tone={RESULT_TONE[x.result] || "muted"}>{RESULT_NAME[x.result] || x.result}</StatusChip>
                  {x.evidence_code && <span className="mono"> {x.evidence_code}</span>}
                  {detailText(x.detail) && <span className="sub"> {detailText(x.detail)}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Chases({ code, chases, onDone }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const open = chases.filter((c) => c.status !== "ready");   // 已登记已发（待发，含台账行催办）的不再列
  if (!open.length) return null;
  const send = async (id) => {
    setBusy(true); setErr("");
    try { await api.sendMaterialChase(code, id); onDone(); } catch (e) { setErr(typeof e.message === "string" ? e.message : "登记失败"); } finally { setBusy(false); }
  };
  return (
    <div className="mt8" aria-label="催收函">
      {open.map((c) => (
        <div key={c.id} className="pnl pad mb8">
          <div className="sb"><b>催收函 · {c.items.join("、")}</b><span className="sub">{c.status_name}</span></div>
          {c.body ? <div className="sub mt6">{c.body}</div> : <div className="sub mt6">Agent 正在拟稿…</div>}
          {c.body && <button type="button" className="u-btn sm mt6" disabled={busy} onClick={() => send(c.id)}>审过，登记已发接口人</button>}
        </div>
      ))}
      {err && <div className="err" role="alert">{err}</div>}
    </div>
  );
}

// 第三批：逐项登记——人工改状态（未提供 / 已收未传 / 替代或不适用须写说明 / 已入库须给资料编号）与客户承诺提供日期。
const MARK_NAME = { missing: "未提供", offline: "已收未传", substitute: "替代 / 不适用", stored: "已入库" };

function LedgerRow({ code, it, run, mark }) {
  const [st, setSt] = useState(it.status in MARK_NAME ? it.status : "missing");
  const [note, setNote] = useState(it.note || "");
  const [ev, setEv] = useState(it.evidence_code || "");
  const [due, setDue] = useState(it.due_on || "");
  const ready = (st !== "substitute" || note.trim()) && (st !== "stored" || ev.trim());
  return (
    <tr>
      <td className="mono">{it.code}</td>
      <td>{it.name}{it.required && <span className="sub"> · 必需</span>}<div className="sub">{it.provider}</div></td>
      <td>
        <div className="cap">{it.status_name || MARK_NAME[it.status] || it.status}</div>
        <select aria-label={`${it.code} 状态`} value={st} onChange={(e) => setSt(e.target.value)}>
          {Object.entries(MARK_NAME).map(([k, n]) => <option key={k} value={k}>{n}</option>)}
        </select>
        {st === "stored" && <input className="mono" aria-label={`${it.code} 资料编号`} placeholder="D-xx" value={ev} maxLength={16} onChange={(e) => setEv(e.target.value)} />}
        <input aria-label={`${it.code} 说明`} placeholder={st === "substitute" ? "用什么替代或为什么不适用" : "说明（可空）"} value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
        <button type="button" className="u-btn sm" disabled={!ready} onClick={() => mark(it.code, { status: st, note: note.trim(), evidence_code: st === "stored" ? ev.trim() : "" })}>保存状态</button>
      </td>
      <td>
        <div className="cap">{it.due_on ? `承诺 ${it.due_on}` : "未登记"}{it.overdue && <> <StatusChip tone="danger">逾期</StatusChip></>}</div>
        <input type="date" aria-label={`${it.code} 承诺提供日期`} value={due} onChange={(e) => setDue(e.target.value)} />
        <button type="button" className="u-btn sm" disabled={!due} onClick={() => run(() => api.setMaterialDue(code, it.code, due))}>登记日期</button>
        {it.due_on && <button type="button" className="u-btn sm" onClick={() => run(async () => { await api.setMaterialDue(code, it.code, null); setDue(""); })}>清除日期</button>}
      </td>
    </tr>
  );
}

function Ledger({ code, items, run, mark, fail }) {
  return (
    <div className="mt8" aria-label="逐项登记">
      <div className="tbl-wrap">
        <table className="tbl" aria-label="逐项登记">
          <thead><tr><th align="left">编号</th><th align="left">资料</th><th align="left">状态</th><th align="left">承诺提供日期</th></tr></thead>
          <tbody>{items.map((it) => <LedgerRow key={it.code} code={code} it={it} run={run} mark={mark} />)}</tbody>
        </table>
      </div>
      <SaveFail msg={fail?.msg} onRetry={fail?.retry} />
    </div>
  );
}

const TONE = { stored: "ok", blocked: "danger", offline: "warn", substitute: "muted", missing: "muted" };

function Baseline({ v }) {
  const c = v.counts || {};
  return (
    <div className="mt8" aria-label="资料清单基线">
      <div className="row wrap">
        <b>资料清单基线 {v.items.length} 项</b>
        <StatusChip tone="ok">已回流 {c.stored || 0}</StatusChip>
        {v.overdue > 0 && <StatusChip tone="danger">逾期 {v.overdue} · 已冒泡</StatusChip>}
        {v.required_open > 0 && <StatusChip tone="warn">必需未到 {v.required_open}</StatusChip>}
      </div>
      <div className="tbl-wrap">
        <table className="tbl" aria-label="资料清单基线表">
          <thead><tr><th align="left">清单项</th><th align="left">提供人</th><th align="left">截止</th><th align="left">状态</th></tr></thead>
          <tbody>
            {v.items.map((it) => (
              <tr key={it.code}>
                <td><span className="mono">{it.code}</span> {it.name}{it.required && <span className="sub"> · 必需</span>}</td>
                <td>{it.provider || "—"}</td>
                <td className="mono">{it.due_on ? it.due_on.slice(5) : "—"}</td>
                <td><StatusChip tone={it.overdue ? "danger" : TONE[it.status] || "muted"}>{it.status_name || MARK_NAME[it.status] || it.status}{it.overdue ? " · 逾期" : ""}</StatusChip>
                  {it.evidence_code && <span className="mono"> {it.evidence_code}</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function PendingRow({ code, ev, name, items, run }) {
  const [item, setItem] = useState("");
  return (
    <tr>
      <td><span className="mono">{ev}</span>{name && <span> {name}</span>}</td>
      <td>
        <select aria-label={`${ev} 归入清单项`} value={item} onChange={(e) => setItem(e.target.value)}>
          <option value="">选清单项…</option>
          {items.map((it) => <option key={it.code} value={it.code}>{it.code} {it.name}</option>)}
        </select>
      </td>
      <td><button type="button" className="u-btn sm" disabled={!item}
        onClick={() => run(() => api.markMaterial(code, item, { status: "stored", note: "", evidence_code: ev }))}>确认归入</button>
        <button type="button" className="u-btn sm" title="不属于资料清单（如会议签到表），不删、可撤销"
          onClick={() => run(async () => {
          await api.excludeMaterial(code, ev);
          offerUndo({ text: `${ev} 已标为不入库`, undo: () => run(() => api.includeMaterial(code, ev)) });   // issue 1731：状态改动 10 秒可撤销
        })}>不入库</button></td>
    </tr>
  );
}

// 已入库、没挂清单项的资料：本次导入的给文件名，以前的只给资料编号；没回流的清单项排在前面
// issue 1345：标了“不入库”的单列，可撤销（资料不删）
function Excluded({ code, ids, run }) {
  if (!ids.length) return null;
  return (
    <div className="mt8" aria-label="不入库">
      <span className="sub">不属于资料清单、标为不入库 {ids.length} 份：</span>
      {ids.map((ev) => (
        <span key={ev} className="ml6"><span className="mono">{ev}</span>
          <button type="button" className="u-btn sm ml6" onClick={() => run(() => api.includeMaterial(code, ev))}>撤销</button></span>
      ))}
    </div>
  );
}

function Pending({ code, v, results, run }) {
  const ids = v.unlinked || [];
  if (!ids.length) return <Excluded code={code} ids={v.excluded || []} run={run} />;
  const names = Object.fromEntries((results || []).filter((x) => x.evidence_code).map((x) => [x.evidence_code, x.filename]));
  const items = [...v.items].sort((a, b) => (a.status === "stored") - (b.status === "stored"));
  return (
    <div className="mt8" aria-label="待你确认">
      <div className="row wrap"><b>{results ? `本次导入 ${results.length} 份 · ` : ""}待你确认 {ids.length}</b>
        <span className="sub">没按编号或文件名对上清单项，选一项确认归入</span></div>
      <div className="tbl-wrap">
        <table className="tbl" aria-label="待你确认归入">
          <thead><tr><th align="left">文件</th><th align="left">归入清单项</th><th /></tr></thead>
          <tbody>{ids.map((ev) => <PendingRow key={ev} code={code} ev={ev} name={names[ev] || ""} items={items} run={run} />)}</tbody>
        </table>
      </div>
      <Excluded code={code} ids={v.excluded || []} run={run} />
    </div>
  );
}

export default function MaterialImport({ code, onChange }) {
  const [v, setV] = useState(null);
  const [bad, setBad] = useState(false);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [results, setResults] = useState(null);
  const [rows, setRows] = useState(false);
  const [markFail, setMarkFail] = useState(null);   // issue 2194：{ msg, retry } 台账状态没保存上
  const vRef = useRef(v);
  vRef.current = v;   // 回滚点取提交时的当前值
  const load = useCallback(() => {
    setBad(false);
    api.materials(code).then(setV).catch(() => setBad(true));
  }, [code]);
  useEffect(load, [load]);
  // issue 2194（总成 2.7）：逐项登记改状态乐观更新——该行先显示新状态，成功按服务端实况刷新；失败回滚并给“没保存上 · 原因 · 重试”
  const mark = (item, body) => {
    setMarkFail(null);
    return optimistic({
      prev: vRef.current, set: setV, page: `/project/${code}/collect`, action: "material.mark",
      apply: (x) => ({ ...x, items: x.items.map((i) => (i.code === item ? { ...i, ...body, status_name: MARK_NAME[body.status] } : i)) }),
      commit: async () => { await api.markMaterial(code, item, body); },
    }).then((r) => {
      if (r.ok) { load(); onChange?.(); } else setMarkFail({ msg: r.message, retry: () => mark(item, body) });
    });
  };
  if (bad) return <LoadFail what="资料台账" onRetry={load} />;
  if (!v) return <Loading inline />;
  const c = v.counts || {};
  const run = async (fn) => {
    setBusy(true); setErr("");
    try { await fn(); onChange?.(); } catch (e) { setErr(typeof e.message === "string" ? e.message : "操作失败"); } finally { setBusy(false); }
  };
  const chase = () => run(async () => { await api.chaseMaterials(code); load(); });
  return (
    <section className="pnl pad mb8" aria-label="资料回流">
      <div className="row wrap">
        <b>资料回流</b>
        <span className="sub">以资料清单为基线，没回流的冒泡 · 资料台账 {v.items.length} 项 · 已回收 {c.stored || 0} · 逾期 {v.overdue} · 必需未到 {v.required_open}</span>
        <span className="f1" />
        {v.overdue > 0 && <button type="button" className="u-btn sm" disabled={busy || !!v.refusal} onClick={chase}>起草催收（{v.overdue}）</button>}
        <button type="button" className="u-btn sm" onClick={() => api.clientMaterialsXlsx(code).catch((e) => setErr(typeof e.message === "string" ? e.message : "下载失败"))}>下载给客户的资料清单（Excel）</button>
        <button type="button" className="u-btn sm" aria-expanded={rows} onClick={() => setRows(!rows)}>逐项登记</button>
        <button type="button" className="u-btn pri" disabled={!!v.refusal} aria-expanded={open} onClick={() => setOpen(!open)}>导入文件夹 / 压缩包 / 离线包</button>
      </div>
      {v.refusal && <div className="mt6" role="note"><StatusChip tone="warn">{v.refusal}</StatusChip></div>}
      {open && !v.refusal && (
        <div className="mt8" aria-label="回收投放区">
          {/* 六期 A210：投放区与页头“导入”共用同一个导入面板；无编号的选“资料”后归入资料台账 */}
          <ImportPanel code={code} disabled={busy} onChanged={onChange}
            onIntake={(r) => { setResults(r.results); setV(r.ledger); }} />
        </div>
      )}
      {err && <div className="err mt6" role="alert">{err}</div>}
      {results && <ImportResults results={results} />}
      <Pending code={code} v={v} results={results} run={(fn) => run(async () => { await fn(); load(); })} />
      <Baseline v={v} />
      {rows && <Ledger code={code} items={v.items} run={(fn) => run(async () => { await fn(); load(); })} mark={mark} fail={markFail} />}
      <Chases code={code} chases={v.chases || []} onDone={load} />
    </section>
  );
}
