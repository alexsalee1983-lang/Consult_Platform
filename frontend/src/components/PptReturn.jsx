// 四期 A43：下载改完传回（PPT）。下载带隐藏编号的 PPT → 本地改完传回 → 平台逐页比对、分类；
// 措辞、版式、新增直接生效；事实、口径要选处理方式；删页并页须项目经理确认（规则在 app/project/component_return.py）。
import { useState } from "react";
import { api } from "../api.js";

const CAT_CLS = { 事实: "c-a", 口径: "c-a", 结构: "c-r" };
export const OPTION_NAME = {
  sync: "回写并同步其他组件", here: "只改这一处", skip: "不要这处改动",
  project: "全项目都这样改", apply: "确认（项目经理）",
};

export default function PptReturn({ code, dcode, onChanged }) {
  const [file, setFile] = useState(null);
  const [res, setRes] = useState(null);
  const [pick, setPick] = useState({});
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const download = async () => {
    try { await api.exportPpt(code, dcode); } catch (e) { setErr(e.message || "下载失败"); }
  };
  const send = async (f, decisions) => {
    setBusy(true); setErr("");
    try {
      const r = await api.componentReturn(code, dcode, f, decisions);
      setRes(r);
      if (!r.needs_decision) onChanged?.();
    } catch (e) {
      setErr(typeof e.detail === "object" && e.detail?.summary ? e.detail.summary : e.message || "传回失败");
    } finally { setBusy(false); }
  };
  const choose = (f) => { setFile(f); setRes(null); setPick({}); if (f) send(f, {}); };
  const asks = (res?.items || []).filter((i) => i.options.length);
  const ready = asks.every((i) => pick[i.id]);
  return (
    <div aria-label="下载改完传回" style={{ marginTop: 12, borderTop: "1px solid var(--ln2)", paddingTop: 8 }}>
      <div className="sub">本地改：下载 PPT（每页元素带隐藏编号）→ 在 Office 里改完 → 传回，平台逐页比对。</div>
      <div style={{ display: "flex", gap: 8, alignItems: "center", marginTop: 6, flexWrap: "wrap" }}>
        <button type="button" className="btn sm" onClick={download}>下载 PPT</button>
        <label className="btn sm">传回改好的 PPT
          <input type="file" aria-label="传回改好的 PPT" accept=".pptx" hidden disabled={busy}
            onChange={(e) => choose(e.target.files?.[0] || null)} />
        </label>
        {busy && <span className="sub">比对中…</span>}
      </div>
      {res && (
        <ul className="lst" aria-label="传回改动" style={{ marginTop: 6 }}>
          {res.items.map((i) => (
            <li key={i.id}>
              <span className={`chip ${CAT_CLS[i.category] || ""}`}>{i.category}{i.kind ? ` · ${i.kind}` : ""}</span>{" "}
              第 {i.no} 页：{i.old && <s>{i.old}</s>} {i.new}
              {i.hint && <span className="sub"> {i.hint}</span>}
              {i.options.length > 0 && res.needs_decision && (
                <span style={{ marginLeft: 6 }}>
                  {i.options.map((o) => (
                    <button key={o} type="button" className={`btn sm${pick[i.id] === o ? " on" : ""}`}
                      onClick={() => setPick({ ...pick, [i.id]: o })}>{OPTION_NAME[o]}</button>
                  ))}
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {res?.needs_decision && (
        <button type="button" className="btn sm" disabled={!ready || busy} onClick={() => send(file, pick)}>按所选处理并保存</button>
      )}
      {res && !res.needs_decision && (
        <div className="sub" style={{ marginTop: 6 }}>
          已保存：{res.changed.length ? res.changed.map((c) => `第 ${c.seq} 章 v${c.version}`).join("、") : "正文没有变化"}
          {res.marked > 0 && `；引用同一事实的 ${res.marked} 章已标“需更新”`}
          {res.project_wide.length > 0 && "；口径改动请到定制项写成全项目规则"}
          {res.review_note && `；${res.review_note}`}
        </div>
      )}
      {err && <div className="note-amber" style={{ marginTop: 6 }}>{err}</div>}
    </div>
  );
}
