// 六期 A108 资料清单台账（现场访谈 › 回收 › 资料；#1204 接前端）：每项五种状态之一、证据编号、客户承诺提供日期；
// 批量拖入按隐藏编号或文件名挂项（先过机密级检测，逐份给结果）；人工改状态（替代须写说明、已入库须给 D-xx）；
// 到期未提供的起草催收函（Agent 拟稿，后台任务），审过可改正文后一键标为待发——平台不外发。
// A107：交给客户的资料清单 Excel 在这里下载。授权未签回、严格档时 refusal 非空，拖入入口灰掉。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { EmptyState, StatusChip } from "./kit.jsx";
import { LoadFail, Loading } from "./common.jsx";

const TONE = { stored: "ok", substitute: "muted", offline: "warn", missing: "danger", blocked: "danger" };
const MARKS = [["missing", "未提供"], ["offline", "已收未传"], ["substitute", "替代 / 不适用"], ["stored", "已入库"]];
const RESULT = { stored: "已入库", blocked: "被拦截退回", duplicate: "重复", rejected: "未收" };
const msg = (e) => (typeof e?.message === "string" ? e.message : "操作失败");

function Row({ code, m, busy, run }) {
  const [edit, setEdit] = useState(null);   // {status, note, evidence_code}
  const [due, setDue] = useState(m.due_on);
  const need = edit && ((edit.status === "substitute" && !edit.note.trim()) || (edit.status === "stored" && !edit.evidence_code.trim()));
  return (
    <tr>
      <td>{m.name}{m.required && <span className="sub"> · 必需</span>}<div className="sub mono">{m.code}</div></td>
      <td>{m.provider}</td>
      <td><StatusChip tone={TONE[m.status] || "muted"}>{m.status_name}</StatusChip>
        {m.overdue && <> <StatusChip tone="danger">逾期</StatusChip></>}
        {m.note && <div className="sub">{m.note}</div>}</td>
      <td className="mono">{m.evidence_code || "—"}</td>
      <td>
        <input className="inp" type="date" aria-label={`${m.name} 承诺提供日期`} value={due} onChange={(e) => setDue(e.target.value)} />
        {due !== m.due_on && <button type="button" className="btn sm" disabled={busy} onClick={() => run(() => api.setMaterialDue(code, m.code, due))}>保存</button>}
      </td>
      <td>
        {edit ? (
          <div className="row wrap">
            <select className="inp" aria-label="改为状态" value={edit.status} onChange={(e) => setEdit({ ...edit, status: e.target.value })}>
              {MARKS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
            {edit.status === "stored" && <input className="inp" aria-label="证据编号" placeholder="D-xx" maxLength={16} value={edit.evidence_code} onChange={(e) => setEdit({ ...edit, evidence_code: e.target.value })} />}
            <input className="inp" aria-label="说明" placeholder={edit.status === "substitute" ? "替代说明（必填）" : "说明（选填）"} maxLength={200} value={edit.note} onChange={(e) => setEdit({ ...edit, note: e.target.value })} />
            <button type="button" className="btn sm" disabled={busy || need} onClick={() => run(async () => { await api.markMaterial(code, m.code, edit); setEdit(null); })}>确定</button>
            <button type="button" className="btn sm" onClick={() => setEdit(null)}>取消</button>
          </div>
        ) : <button type="button" className="btn sm" onClick={() => setEdit({ status: m.status === "blocked" ? "missing" : m.status, note: "", evidence_code: m.evidence_code })}>改状态</button>}
      </td>
    </tr>
  );
}

function Chase({ code, ch, busy, run }) {
  const [body, setBody] = useState(ch.body);
  return (
    <div className="pnl pad mt8" aria-label={`催收函 ${ch.id}`}>
      <div className="sb"><b>催收函 · 致 {ch.recipient}</b><StatusChip tone={ch.status === "ready" ? "ok" : "warn"}>{ch.status_name}</StatusChip></div>
      <div className="sub">涉及 {ch.items.length} 项资料{ch.sent_by ? ` · ${ch.sent_by} 已审` : ""}</div>
      {ch.status === "drafting" && <div className="sub">正在起草，稍后刷新查看。</div>}
      {ch.status === "draft" && (
        <>
          <textarea className="inp w100" rows={5} aria-label="催收函正文" maxLength={2000} value={body} onChange={(e) => setBody(e.target.value)} />
          <button type="button" className="btn sm" disabled={busy || !body.trim()} onClick={() => run(() => api.sendChase(code, ch.id, body))}>审过，标为待发接口人</button>
          <span className="sub"> 平台不外发，由你发给客户接口人</span>
        </>
      )}
      {ch.status === "ready" && <textarea className="inp w100" rows={5} readOnly aria-label="催收函正文（待发）" value={ch.body} />}
    </div>
  );
}

export default function Materials({ code }) {
  const [d, setD] = useState(null);
  const [bad, setBad] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [results, setResults] = useState(null);
  const load = useCallback(() => {
    setBad(false);
    return api.materials(code).then(setD).catch(() => setBad(true));
  }, [code]);
  useEffect(() => { load(); }, [load]);
  const run = async (fn) => {
    setBusy(true);
    setErr("");
    try { await fn(); await load(); } catch (e) { setErr(msg(e)); } finally { setBusy(false); }
  };
  if (bad) return <LoadFail what="资料清单台账" onRetry={load} />;
  if (!d) return <Loading inline />;
  const drop = (files) => files.length && run(async () => { const r = await api.materialsIntake(code, files); setResults(r.results); });
  const open = d.chases.filter((x) => x.status !== "ready").length;
  return (
    <section className="pnl pad" aria-label="资料清单台账">
      <div className="sb">
        <h2 className="h2">资料清单 {d.items.length}</h2>
        <span className="row">
          {d.required_open > 0 && <StatusChip tone="danger">必需未到 {d.required_open}</StatusChip>}
          {d.overdue > 0 && <StatusChip tone="danger">逾期 {d.overdue}</StatusChip>}
          <button type="button" className="btn sm" onClick={() => api.clientMaterialsXlsx(code).catch((e) => setErr(msg(e)))}>下载给客户的资料清单（Excel）</button>
        </span>
      </div>
      {d.refusal ? <div className="note-amber" role="status">{d.refusal}</div> : (
        <label className="pnl pad row wrap" aria-label="拖入资料"
          onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); drop([...e.dataTransfer.files]); }}>
          <span className="sub">把客户资料拖到这里，或</span>
          <input type="file" multiple aria-label="选择资料文件" disabled={busy} onChange={(e) => { drop([...e.target.files]); e.target.value = ""; }} />
          <span className="sub">按隐藏编号或文件名自动挂到清单项；先过机密级检测，一次最多 20 份</span>
        </label>
      )}
      {results && (
        <ul className="lst" aria-label="拖入结果">
          {results.map((r) => (
            <li key={r.filename}>{r.filename} → {r.item_name || "未挂项"} · <StatusChip tone={r.result === "stored" ? "ok" : "danger"}>{RESULT[r.result] || r.result}</StatusChip>
              {r.evidence_code && <span className="mono"> {r.evidence_code}</span>}</li>
          ))}
        </ul>
      )}
      {d.items.length ? (
        <div className="tbl-wrap">
          <table className="tbl" aria-label="资料清单">
            <thead><tr><th align="left">资料</th><th align="left">提供人</th><th align="left">状态</th><th align="left">证据</th><th align="left">承诺提供</th><th align="left">操作</th></tr></thead>
            <tbody>{d.items.map((m) => <Row key={`${m.code}:${m.status}:${m.due_on}`} code={code} m={m} busy={busy} run={run} />)}</tbody>
          </table>
        </div>
      ) : <EmptyState title="本项目没有资料清单">资料清单随调研包生成。</EmptyState>}
      {d.unlinked.length > 0 && <div className="sub mt8">未挂到清单项的资料：<span className="mono">{d.unlinked.join("、")}</span></div>}
      <div className="row mt8">
        <button type="button" className="btn sm" disabled={busy || !d.overdue || open > 0} onClick={() => run(() => api.chaseMaterials(code))}>起草催收函</button>
        <span className="sub">{d.overdue ? `到期未提供 ${d.overdue} 项，Agent 拟稿后你审过再发` : "没有到期未提供的资料"}</span>
      </div>
      {d.chases.map((ch) => <Chase key={`${ch.id}:${ch.status}`} code={code} ch={ch} busy={busy} run={run} />)}
      {err && <div className="err" role="alert">{err}</div>}
    </section>
  );
}
