// 五期 A21：签署锁定的依据清单 + 依据变化 + 一键生成更正版 / 增量版 + 只看增量。规则都在后端（app/project/basis_lock.py）。
import { useEffect, useState } from "react";
import { api } from "../api.js";

const ver = (v) => (v ? `v${v}` : "版本未知");

export default function BasisPanel({ code, dcode, tick, onChanged }) {
  const [b, setB] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let live = true;
    api.basis(code, dcode).then((x) => live && setB(x)).catch(() => live && setB(null));
    return () => { live = false; };
  }, [code, dcode, tick]);

  if (!b || (!b.signed_version && !b.pending)) return null;

  async function start() {
    setBusy(true);
    setError("");
    try {
      const r = await api.startCorrection(code, dcode);
      setB({ ...r.state, is_manager: b.is_manager });
      await onChanged?.();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const repair = b.changes.some((c) => c.change !== "updated");
  return (
    <section className="pnl pad" aria-label="签署依据">
      <div className="sb">
        <span className="cap">{b.baseline ? "基线交付包 · " : ""}签署依据</span>
        <span className="mono sub">签署版 {ver(b.signed_version)}</span>
      </div>
      <div className="sub">签署时锁定 {b.basis.length} 条知识条目版本，签后不随知识库变化。</div>
      {b.basis.length > 0 && (
        <button className="btn" onClick={() => setOpen(!open)}>{open ? "收起依据清单" : "查看依据清单"}</button>
      )}
      {open && (
        <ul className="lst">
          {b.basis.map((e) => (
            <li key={`${e.doc_id}-${e.version}`} className="sub">
              <span className="mono">{e.doc_id} {ver(e.version)}</span> · {e.sections.map((s) => `第 ${s.section} 章 ${s.blocks.length} 段`).join("、")}
            </li>
          ))}
        </ul>
      )}
      {b.changes.length > 0 && (
        <div className="note-amber" role="status">
          依据有变化：{b.changes.map((c) => `${c.doc_id} ${ver(c.version)} ${c.change_name}`).join("；")}
        </div>
      )}
      {error && <div className="err" role="alert">{error}</div>}
      {b.changes.length > 0 && b.status === "signed" && b.is_manager && (
        <button className="btnp" disabled={busy} onClick={start}>{repair ? "生成更正版草稿" : "生成增量版草稿"}（只改受影响段落）</button>
      )}
      {b.pending && (
        <div className="sub">{b.pending.name} {ver(b.pending.version)} 起草中：改写标“待更正”的段落、删去标记后，按原签署门禁重新评审、提交、签署。</div>
      )}
      {b.pending && b.increment.length > 0 && (
        <ul className="lst" aria-label="增量">
          {b.increment.map((x) => (
            <li key={x.section} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
              <span>第 {x.section} 章 {x.title} <span className="sub mono">{ver(x.from_version)} → {ver(x.to_version)}</span></span>
              {x.changed.map((p) => <div key={p.i} className="sub" style={{ whiteSpace: "pre-wrap" }}>{p.text}</div>)}
              {x.removed > 0 && <span className="sub">删去 {x.removed} 段</span>}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
