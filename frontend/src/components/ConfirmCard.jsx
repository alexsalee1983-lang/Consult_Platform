import { useState } from "react";
import { api, KIND_CLS } from "../api.js";
import EvidencePair from "./CardEvidence.jsx";
import { blockedReason, can } from "../allowed.js";

// 一张确认卡：Agent 给出的选项、推荐和理由、影响；顾问选一个选项或写意见（规则见 app/project/confirmations.py）。
// 处理过的卡不能再处理；交付链在等这张卡时，卡都处理完会自动继续。
// evidence（四期 A32②，可选）：卡里引用的两处证据原文片段，并排显示
// 五期 A65 统一卡片：显示类型、是否卡门禁；卡有推荐时选别的选项须写理由（后端同规则，见 app/project/card_model.py）
export default function ConfirmCard({ c, onDone, showProject = false, evidence = null }) {
  const [writing, setWriting] = useState(false);
  const [overriding, setOverriding] = useState("");   // 推翻推荐时选的选项，写完理由再提交
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const options = c.options || [];

  async function submit(choice, resolution) {
    setBusy(true);
    setError("");
    try {
      await api.resolve(c.id, { choice, resolution });
      setWriting(false);
      setOverriding("");
      setText("");
      await onDone?.();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const dcode = c.deliverable_code ?? c.deliverable;
  const seq = c.section_seq ?? c.section;
  const where = [showProject && c.project_code, dcode, seq && `第 ${seq} 章`].filter(Boolean).join(" · ");
  return (
    <li className="card" aria-label={`确认卡：${c.title}`}>
      <div className="sb"><span className="row" style={{ gap: 6 }}>{c.type && c.type !== c.kind && <span className="chip c-n">{c.type}</span>}<span className={`chip ${KIND_CLS[c.kind] || "c-n"}`}>{c.kind}</span>{c.gate && <span className="chip c-r">卡门禁</span>}</span><span className="sub">{c.agent}</span></div>
      <div style={{ fontWeight: 600 }}>{c.title}</div>
      {where && <div className="sub mono">{where}</div>}
      {options.length > 0 && (
        <div className="opts">
          {options.map((o) => (
            <div key={o.key} className={`opt${o.key === c.recommendation ? " rec" : ""}`}>
              <span className="mono">{o.key}</span><span>{o.text}</span>
              {o.key === c.recommendation && <span className="chip c-a">推荐</span>}
            </div>
          ))}
        </div>
      )}
      {c.reason && <div className="sub">理由：{c.reason}</div>}
      {c.impact && <div className="sub">影响：{c.impact}</div>}
      <EvidencePair items={evidence} />
      {error && <div className="err" role="alert">{error}</div>}
      {!can(c, "resolve") ? (
        <div className="sub" role="note">{blockedReason(c, "resolve", "等项目经理处理")}</div>
      ) : writing || overriding ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <textarea className="inp" rows={3} maxLength={2000} value={text} aria-label={overriding ? "推翻推荐的理由" : "意见"}
            placeholder={overriding ? `没有选推荐的 ${c.recommendation}，写下选 ${overriding} 的理由` : "写下你的意见或改写后的做法"} onChange={(e) => setText(e.target.value)} />
          <div className="row">
            <button className="btnp" disabled={busy || !text.trim()} onClick={() => submit(overriding, text.trim())}>{overriding ? `选 ${overriding} 并提交理由` : "提交意见"}</button>
            <button className="btn" disabled={busy} onClick={() => { setWriting(false); setOverriding(""); }}>取消</button>
          </div>
        </div>
      ) : (
        <div className="row" style={{ flexWrap: "wrap" }}>
          {options.map((o) => (
            <button key={o.key} className={o.key === c.recommendation ? "btnp" : "btn"} disabled={busy} onClick={() => (c.recommendation && o.key !== c.recommendation ? setOverriding(o.key) : submit(o.key, ""))}>
              {o.key === c.recommendation ? `采纳 ${o.key}` : `选 ${o.key}`}
            </button>
          ))}
          <button className="btn" disabled={busy} onClick={() => setWriting(true)}>{options.length ? "我来改写" : "写意见"}</button>
          {!options.length && <button className="btn" disabled={busy} onClick={() => submit("", "已确认")}>确认</button>}
        </div>
      )}
    </li>
  );
}
