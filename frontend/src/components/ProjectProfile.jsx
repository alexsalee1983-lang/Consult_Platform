import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { LoadFail } from "./common.jsx";

// 五期 A56“只有你知道的”：字段由产品配置 inputs.ask 声明（不写死在页面）。
// 立项页（不传 dcode）与 D1 页一次收齐项目画像；D5、D7、D8 页自动带入已填的值，只有缺必填项才要人补。
export default function ProjectProfile({ code, dcode = "", readOnly = false, onMissing, onSaved }) {
  const [data, setData] = useState(null);
  const [vals, setVals] = useState({});
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const load = useCallback(() => {
    setFailed(false);
    api.projectProfile(code, dcode).then((r) => {
      setData(r);
      setVals(Object.fromEntries(r.fields.map((f) => [f.key, f.value])));
      onMissing?.(r.missing.length);
    }).catch(() => setFailed(true));   // #1092 走查 #12：失败明示，不再当成“没有字段”整块隐藏
  }, [code, dcode, onMissing]);
  useEffect(load, [load]);
  if (failed && !data) return <LoadFail what="项目画像" onRetry={load} />;
  if (!data || !data.fields.length) return null;
  const dirty = data.fields.some((f) => (vals[f.key] || "") !== f.value);
  async function save() {
    setBusy(true);
    setMsg("");
    try {
      const changed = Object.fromEntries(data.fields.filter((f) => (vals[f.key] || "") !== f.value).map((f) => [f.key, vals[f.key] || ""]));
      const r = await api.saveProjectProfile(code, changed);
      setMsg(r.changed.length ? `已保存 ${r.changed.length} 项` : "没有变化");
      load();
      onSaved?.();
    } catch (e) {
      setMsg(e.detail?.summary || e.message);
    } finally {
      setBusy(false);
    }
  }
  const shared = !dcode || dcode === "D1";
  return (
    <section className="pnl pad col g10" aria-label="只有你知道的">
      <div className="sb">
        <h2 className="h2">只有你知道的</h2>
        {data.missing.length > 0 && <span className="u-chip c-a">缺 {data.missing.length} 项必填</span>}
      </div>
      <div className="sub">{shared ? "项目画像：在这里一次填好，目标方案、实施路线图、结项汇报起草时自动带入，有变化再回来改。" : "已在立项或启动包填过的项自动带入；改了会同步到用到它的交付件。"}</div>
      {data.fields.map((f) => (
        <label key={f.key} className="col g4">
          <span className="cap">{f.label}{f.required ? " *" : ""}{!shared && f.profile && f.value ? " · 已从项目画像带入" : ""}</span>
          <textarea className="inp" rows={2} aria-label={f.label} placeholder={f.hint} maxLength={2000} disabled={readOnly}
            value={vals[f.key] || ""} onChange={(e) => setVals({ ...vals, [f.key]: e.target.value })} />
        </label>
      ))}
      {!readOnly && (
        <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
          <button className="u-btn pri" disabled={busy || !dirty} onClick={save}>{busy ? "保存中…" : "保存"}</button>
          {msg && <span className="sub" role="status">{msg}</span>}
        </div>
      )}
    </section>
  );
}
