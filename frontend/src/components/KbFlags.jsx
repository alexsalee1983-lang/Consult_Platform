import { useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";

// #696：单一来源提示与“确认已有第二来源”（四期 B42 第④层），以及报告疑似投毒的入口。
// 能不能确认由后端判（只限非作者知识专家），界面原样显示后端提示。
export default function KbFlags({ docId, versionId, singleSource, canCorroborate, onChanged }) {
  const [single, setSingle] = useState(!!singleSource);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const corroborate = async () => {
    setBusy(true);
    setErr("");
    try {
      const r = await api.kbCorroborate(versionId);
      setSingle(r.single_source);
      onChanged?.();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="row" style={{ flexWrap: "wrap", gap: 6 }} aria-label="来源与投毒">
      {single && <span className="chip c-a" title="只有一个人提供的说法，检索时降权">单一来源 · 检索降权</span>}
      {single && canCorroborate && (
        <button type="button" className="btn sm" disabled={busy} onClick={corroborate}>确认已有第二来源</button>
      )}
      <Link className="btn sm" to={`/kb/poison?doc=${encodeURIComponent(docId)}`}>报告疑似投毒</Link>
      {err && <span className="err" role="alert">{err}</span>}
    </div>
  );
}
