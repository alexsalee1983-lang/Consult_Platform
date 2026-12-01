import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";

// 五期 A61 多文件交付件（示意 20-D6 v2）：本次文件清单（按基线与触发条件预填，增减记定制项、项目经理确认后生效）
// 与“导出全部”（后台打 zip）。不是多文件交付件时接口 404，本组件不显示。起草、核对由平台在后台做，这里不展示。
export default function DocFiles({ code, dcode, editable, onChanged }) {
  const [data, setData] = useState(null);
  const [adding, setAdding] = useState(false);
  const [title, setTitle] = useState("");
  const [tier, setTier] = useState("");
  const [action, setAction] = useState("新建");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [exporting, setExporting] = useState(false);
  const timer = useRef(null);

  const load = useCallback(() => api.deliverableFiles(code, dcode).then(setData).catch(() => setData(null)), [code, dcode]);
  useEffect(() => { load(); return () => clearTimeout(timer.current); }, [load]);

  async function change(body) {
    setBusy(true);
    setError("");
    try {
      setData(await api.changeDeliverableFiles(code, dcode, body));
      setTitle("");
      setAdding(false);
      await onChanged?.();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  async function exportAll() {
    setError("");
    setExporting(true);
    try {
      const { job_id: jid } = await api.exportDeliverableFiles(code, dcode);
      const poll = async () => {
        try {
          const s = await api.deliverableFilesExport(code, dcode, jid);
          if (s.status === "done") { await api.downloadDeliverableFiles(code, dcode, jid); setExporting(false); return; }
          if (s.status === "failed") { setError(s.error || "导出失败"); setExporting(false); return; }
          timer.current = setTimeout(poll, 3000);
        } catch (e) { setError(e.message); setExporting(false); }
      };
      poll();
    } catch (e) {
      setError(e.message);
      setExporting(false);
    }
  }

  if (!data) return null;
  const on = data.files.filter((f) => f.included);
  const off = data.files.filter((f) => !f.included);
  return (
    <section className="pnl pad" aria-label="本次文件清单">
      <div className="sb">
        <span className="cap">本次文件清单（{data.count} 份）</span>
        {editable && <button type="button" className="btn sm" onClick={() => setAdding(!adding)}>增减</button>}
      </div>
      <div className="sub">按公司文件基线（{data.baseline}）和本项目条件预填；增减记为定制项，项目经理确认后生效。</div>
      <ul className="lst" aria-label="出的文件" style={{ marginTop: 6 }}>
        {on.map((f) => (
          <li key={f.file_key}>
            <span className="chip c-n">{f.tier || "文件"}</span> {f.title}
            <span className="sub"> {f.action}</span>
            {f.custom && <span className="chip c-a" style={{ marginLeft: 4 }}>定制</span>}
            {adding && f.id && (
              <button type="button" className="btn sm" style={{ marginLeft: 6 }} disabled={busy}
                onClick={() => change({ remove: [f.id] })}>去掉</button>
            )}
          </li>
        ))}
      </ul>
      {data.pending.length > 0 && (
        <ul className="lst" aria-label="待项目经理确认的增减">
          {data.pending.map((p) => (
            <li key={p.id} className="sub">待项目经理确认：{p.action === "add" ? "增加" : "去掉"}《{p.title}》</li>
          ))}
        </ul>
      )}
      {off.length > 0 && (
        <details style={{ marginTop: 6 }}>
          <summary className="sub">不出（{off.length} 份）</summary>
          <ul className="lst">
            {off.map((f) => <li key={f.file_key} className="sub">{f.title}：{f.reason}</li>)}
          </ul>
        </details>
      )}
      {adding && (
        <div style={{ display: "flex", gap: 6, marginTop: 8, flexWrap: "wrap", borderTop: "1px solid var(--ln2)", paddingTop: 8 }}>
          <input aria-label="增加的文件名" placeholder="文件名" value={title} maxLength={60} onChange={(e) => setTitle(e.target.value)} />
          <input aria-label="层级" placeholder="层级（办法、规程…）" value={tier} maxLength={16} onChange={(e) => setTier(e.target.value)} style={{ width: 120 }} />
          <select aria-label="处理" value={action} onChange={(e) => setAction(e.target.value)}>
            <option>新建</option><option>修订</option>
          </select>
          <button type="button" className="btn sm" disabled={busy || !title.trim()}
            onClick={() => change({ add: [{ title: title.trim(), tier: tier.trim(), action }] })}>增加</button>
        </div>
      )}
      {data.drafted > 0 && (
        <div style={{ marginTop: 8 }}>
          <button type="button" className="btn sm" disabled={exporting} onClick={exportAll}>
            {exporting ? "正在打包…" : "导出全部"}
          </button>
          <span className="sub"> 每份文件一个 Word，配套表单与对照一个 Word，打成一个 zip</span>
        </div>
      )}
      {error && <div className="sub" style={{ color: "var(--crim)" }}>{error}</div>}
    </section>
  );
}
