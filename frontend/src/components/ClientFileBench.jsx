// 六期 D10（#1160）：对客文件统一工作台工具条（总成 5.7 第 5 条，示意 54 v4 的“统一工作台”工具条）。
// 周报、访谈日程、变更单、数据处置确认书、验收单、离线确认表、删除确认书（#1170）都用它：在线编辑（各文件原有编辑处）｜导入离线修改｜
// 导入客户批注｜导出（自动登记：版本、哈希、操作人、时间）。导入只出对照不落库，由人回到编辑处采用；平台不发邮件。
// 六期 issue 1231（54-v4 MD.diff）：离线稿逐条比对，每处改动选采纳 / 不采纳，“合并为新版本”后回到编辑处再导出。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { fmtTime } from "../localDate.js";

export function latestExport(exports, kind, fileRef = "") {
  return (exports || []).find((e) => e.kind === kind && String(e.ref || "") === String(fileRef || "")) || null;
}

export function mergeHunks(hunks, keep) {   // keep[i]：第 i 处改动采纳（用离线稿）还是不采纳（保留线上版）
  let k = 0;
  return hunks.flatMap((h) => (h.same ? h.same : keep[k++] ? h.added : h.removed)).join("\n");
}

function Offline({ r, mode, onAdopt, onClose }) {
  const changes = (r.hunks || []).filter((h) => !h.same);
  const [keep, setKeep] = useState(() => changes.map(() => true));
  const merge = mode === "offline" && onAdopt && r.hunks;
  return (
    <div className="pnl pad mt6" aria-label={mode === "comments" ? "客户批注" : "离线修改对照"}>
      <div className="row g14">
        <b>{mode === "comments" ? `客户批注 ${r.comments.length} 条` : `离线修改：新增 ${r.added.length} 段，删去 ${r.removed.length} 段`}</b>
        <span className="sub">{merge ? "逐条选采纳或不采纳，合并为新版本后回到编辑处，审一下再导出" : "只是对照，不会自动改动；在上面的编辑处采用后再导出"}</span>
        <span className="f1" />
        {merge && changes.length > 0 && <button type="button" className="u-btn sm" onClick={() => onAdopt(mergeHunks(r.hunks, keep))}>
          合并为新版本（采纳 {keep.filter(Boolean).length} / {changes.length} 处）</button>}
        {mode === "offline" && onAdopt && !r.hunks && <button type="button" className="u-btn sm" onClick={() => onAdopt(r.text)}>采用离线稿</button>}
        <button type="button" className="u-btn sm" onClick={onClose}>收起</button>
      </div>
      {mode === "offline" && !r.added.length && !r.removed.length && <div className="sub">与当前版本一致，没有改动。</div>}
      {merge && changes.length > 0 && (
        <div className="tbl-wrap">
          <table className="tbl" aria-label="离线稿逐条比对">
            <thead><tr><th>第几处</th><th>线上版</th><th>离线稿</th><th>处理</th></tr></thead>
            <tbody>
              {changes.map((h, i) => (
                <tr key={i}>
                  <td>{i + 1}</td>
                  <td>{h.removed.length ? h.removed.map((t, j) => <div key={j}><span className="u-chip c-r">删去</span> {t}</div>) : <span className="sub">（无）</span>}</td>
                  <td>{h.added.length ? h.added.map((t, j) => <div key={j}><span className="u-chip c-g">新增</span> {t}</div>) : <span className="sub">（无）</span>}</td>
                  <td>
                    <div className="row" role="group" aria-label={`第 ${i + 1} 处处理`}>
                      {[[true, "采纳"], [false, "不采纳"]].map(([v, t]) => (
                        <button key={t} type="button" className={`u-btn sm${keep[i] === v ? " on" : ""}`} aria-pressed={keep[i] === v}
                          onClick={() => setKeep((ks) => ks.map((x, j) => (j === i ? v : x)))}>{t}</button>
                      ))}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {mode === "offline" && !merge && (
        <ul className="lst">
          {r.removed.map((t, i) => <li key={`d${i}`}><span className="u-chip c-r">删去</span> {t}</li>)}
          {r.added.map((t, i) => <li key={`a${i}`}><span className="u-chip c-g">新增</span> {t}</li>)}
        </ul>
      )}
      {mode === "comments" && (r.comments.length
        ? <ul className="lst">{r.comments.map((c, i) => <li key={i}>{c.text}</li>)}</ul>
        : <div className="sub">文件里没有批注。</div>)}
    </div>
  );
}

export default function ClientFileBench({ code, kind, title, fileRef = "", onExport, exportLabel = "导出（自动登记）",
  onEdit, editLabel = "在线编辑", base, onAdopt, importable = true, disabled = false, loadLedger, children }) {
  const [last, setLast] = useState(null);
  const [res, setRes] = useState(null);          // { r, mode }
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [bad, setBad] = useState(false);          // 外发登记没取到：不能当成“未导出”
  const load = useCallback(() => {
    // loadLedger：非项目成员的页面（资料删除页的咨询业务负责人）改读自己有权看的外发登记
    Promise.resolve().then(() => (loadLedger ? loadLedger() : api.clientFiles(code)))
      .then((b) => { setBad(false); setLast(latestExport(b?.exports, kind, fileRef)); }).catch(() => setBad(true));
  }, [code, kind, fileRef, loadLedger]);
  useEffect(load, [load]);
  const run = async (fn) => {
    setMsg(""); setErr(""); setBusy(true);
    try { await fn(); } catch (e) { setErr(e.message || "操作失败"); } finally { setBusy(false); }
  };
  const doExport = () => run(async () => {
    const r = await onExport();
    setMsg(`已导出 ${r?.name || title}${r?.version ? `（v${r.version}，已自动登记）` : ""}；平台不发邮件，请经公司渠道交客户`);
    load();
  });
  const onFile = (mode) => (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    run(async () => setRes({ mode, r: await api.clientFileImport(code, kind, f, { ref: fileRef, base }) }));
  };
  const off = busy || disabled;
  return (
    <div aria-label={`${title} 工作台`}>
      <div className="row g14 wrap">
        <b>{title}</b>
        {bad
          ? <span className="err" role="alert">外发登记没取到 <button type="button" className="u-btn sm" onClick={load}>重试</button></span>
          : <span className="u-chip c-n mono">{last ? `v${last.version}` : "未导出"}</span>}
        {last && <span className="sub">最近导出 {fmtTime(last.at)} · {last.actor} · 哈希 {last.sha256.slice(0, 8)}</span>}
        <span className="f1" />
        {onEdit && <button type="button" className="u-btn sm" disabled={off} onClick={onEdit}>{editLabel}</button>}
        {importable && <>
          <label className="u-btn sm">导入离线修改
            <input type="file" accept=".docx" hidden disabled={off} aria-label={`导入离线修改：${title}`} onChange={onFile("offline")} />
          </label>
          <label className="u-btn sm">导入客户批注
            <input type="file" accept=".docx" hidden disabled={off} aria-label={`导入客户批注：${title}`} onChange={onFile("comments")} />
          </label>
        </>}
        {children}
        <button type="button" className="u-btn sm" disabled={off || !onExport} onClick={doExport}>{exportLabel}</button>
      </div>
      {msg && <div className="sub mt6" role="status">{msg}</div>}
      {err && <div className="err mt6" role="alert">{err}</div>}
      {res && <Offline r={res.r} mode={res.mode} onAdopt={onAdopt && ((t) => { onAdopt(t); setRes(null); setMsg("已合并离线稿为新版本，审一下再导出"); })}
        onClose={() => setRes(null)} />}
    </div>
  );
}
