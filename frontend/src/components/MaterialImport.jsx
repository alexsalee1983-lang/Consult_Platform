import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { LoadFail, Loading } from "./common.jsx";
import { StatusChip } from "./kit.jsx";

// 六期 #1232（收口 #1204 A108）：现场访谈 › 回收 › 资料 的导入栏。
// 导入回收：拖入多份 → 先过机密级检测 → 按隐藏编号或文件名挂资料清单项；逐份显示归入与结果。
// 授权未签回、严格档时 refusal 非空，入口灰掉并写原因。逾期项可排催收函（Agent 拟稿），审过后标为待发（平台不外发）。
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
  const open = chases.filter((c) => c.status !== "sent");
  if (!open.length) return null;
  const send = async (id) => {
    setBusy(true); setErr("");
    try { await api.sendMaterialChase(code, id); onDone(); } catch (e) { setErr(typeof e.message === "string" ? e.message : "发送失败"); } finally { setBusy(false); }
  };
  return (
    <div className="mt8" aria-label="催收函">
      {open.map((c) => (
        <div key={c.id} className="pnl pad mb8">
          <div className="sb"><b>催收函 · {c.items.join("、")}</b><span className="sub">{c.status_name}</span></div>
          {c.body ? <div className="sub mt6">{c.body}</div> : <div className="sub mt6">Agent 正在拟稿…</div>}
          {c.body && <button type="button" className="btn sm mt6" disabled={busy} onClick={() => send(c.id)}>审过，发接口人</button>}
        </div>
      ))}
      {err && <div className="err" role="alert">{err}</div>}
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
  const load = useCallback(() => {
    setBad(false);
    api.materials(code).then(setV).catch(() => setBad(true));
  }, [code]);
  useEffect(load, [load]);
  if (bad) return <LoadFail what="资料台账" onRetry={load} />;
  if (!v) return <Loading inline />;
  const c = v.counts || {};
  const run = async (fn) => {
    setBusy(true); setErr("");
    try { await fn(); onChange?.(); } catch (e) { setErr(typeof e.message === "string" ? e.message : "操作失败"); } finally { setBusy(false); }
  };
  const pick = (files) => run(async () => {
    if (!files?.length) return;
    const r = await api.materialsIntake(code, Array.from(files));
    setResults(r.results); setV(r.ledger);
  });
  const chase = () => run(async () => { await api.chaseMaterials(code); load(); });
  return (
    <section className="pnl pad mb8" aria-label="导入回收">
      <div className="row wrap">
        <b>导入回收</b>
        <span className="sub">资料台账 {v.items.length} 项 · 已回收 {c.stored || 0} · 逾期 {v.overdue} · 必需未到 {v.required_open}</span>
        <span className="f1" />
        {v.overdue > 0 && <button type="button" className="btn sm" disabled={busy || !!v.refusal} onClick={chase}>起草催收（{v.overdue}）</button>}
        <button type="button" className="btnp" disabled={!!v.refusal} aria-expanded={open} onClick={() => setOpen(!open)}>导入回收</button>
      </div>
      {v.refusal && <div className="mt6" role="note"><StatusChip tone="warn">{v.refusal}</StatusChip></div>}
      {open && !v.refusal && (
        <label className={`drop mt8${busy ? " busy" : ""}`} aria-label="拖入回收资料">
          <span>拖入或点击选择文件（可多选）· 先过机密级检测，按文件名挂资料清单项</span>
          <input type="file" multiple aria-label="选择回收资料" disabled={busy} onChange={(e) => { pick(e.target.files); e.target.value = ""; }} />
        </label>
      )}
      {err && <div className="err mt6" role="alert">{err}</div>}
      {results && <ImportResults results={results} />}
      {v.unlinked?.length > 0 && <div className="sub mt6">未挂清单项的资料：<span className="mono">{v.unlinked.join("、")}</span></div>}
      <Chases code={code} chases={v.chases || []} onDone={load} />
    </section>
  );
}
