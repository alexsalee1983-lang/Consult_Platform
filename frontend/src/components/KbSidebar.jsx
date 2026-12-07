// 四期 A32③：编辑器知识侧栏。按当前章节推荐相关条款（L4 依据）、公司做法和黄金样例（复用知识检索，规则见 app/project/kb_suggest.py），
// 六期 B48①：顶部按本章槽位显示三态 + 原因（可写 / 勉强 / 不能写，B70 对账，v4 定稿），缺槽一键“缺口转知识任务”（写缺口池，不需另外投料）。
// “插入”把摘录连同出处（【依据：…｜编号】或 [编号]）放到光标处；保存仍走交付件写入，平台核对来源。侧栏只读，不写知识库。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { SLOT_MARK, slotRows, slotSummary } from "../kbWritable.js";

const GROUPS = [["clauses", "相关条款"], ["practices", "公司做法"], ["golden", "黄金样例"]];

export default function KbSidebar({ code, dcode, seq, onInsert }) {
  const [q, setQ] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async (extra) => {
    setBusy(true);
    setError("");
    try {
      setData(await api.kbSuggest(code, dcode, seq, extra));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }, [code, dcode, seq]);
  useEffect(() => { setData(null); load(""); }, [load]);

  const empty = data && GROUPS.every(([k]) => !data[k]?.length);
  return (
    <section className="pnl pad kb-side" aria-label="知识侧栏">
      <div className="sb"><h3 className="h2" style={{ fontSize: 15 }}>知识侧栏</h3><span className="sub">按本章推荐</span></div>
      <SlotGrid code={code} dcode={dcode} seq={seq} />
      <div className="row">
        <input className="inp" maxLength={100} value={q} placeholder="补充检索词（可空）" onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") load(q.trim()); }} />
        <button className="btn sm" disabled={busy} onClick={() => load(q.trim())}>{busy ? "检索中…" : "检索"}</button>
      </div>
      {error && <div className="err" role="alert">{error}</div>}
      {empty && <div className="sub">没有找到相关知识</div>}
      {data && GROUPS.map(([k, label]) => data[k]?.length > 0 && (
        <div key={k} className="kb-side" aria-label={label}>
          <div className="cap">{label}</div>
          {data[k].map((x) => (
            <div key={x.doc_id} className="kb-hit">
              <div className="sb"><span className="mono" style={{ color: "var(--cyan)" }}>{x.doc_id}</span>
                <button className="btn sm" onClick={() => onInsert(x.insert)}>插入</button></div>
              <div style={{ fontWeight: 600 }}>{x.title}{x.heading ? ` / ${x.heading}` : ""}</div>
              {x.authority_label && <div className="sub">{x.authority_label}</div>}
              <div className="sub">{x.excerpt}</div>
            </div>
          ))}
        </div>
      ))}
    </section>
  );
}

function Sq({ state }) {
  const m = SLOT_MARK[state];
  return <i aria-hidden="true" style={{ display: "inline-block", width: 10, height: 10, borderRadius: 2, flex: "none",
    background: m.bg }} />;
}

// 本章知识格子：一排小方块看全貌，下面只列非可写的格（带原因）；取不到不影响写稿
function SlotGrid({ code, dcode, seq }) {
  const [v, setV] = useState(null);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    setV(null);
    setError("");
    api.kbSlots(code, dcode, seq).then(setV).catch(() => setV(null));
  }, [code, dcode, seq]);
  async function push(slot) {
    setBusy(slot);
    setError("");
    try {
      setV(await api.kbSlotGap(code, dcode, seq, slot));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy("");
    }
  }
  if (!v) return null;
  const rows = slotRows(v);
  return (
    <div className="kb-side" aria-label="本章知识格子">
      <div className="sb"><span className="cap">本章知识格子</span>
        <span className="row" style={{ gap: 3 }} title={slotSummary(v)}>{v.slots.map((s) => <Sq key={s.slot} state={s.state} />)}</span></div>
      <div className="sub">{slotSummary(v)}</div>
      {rows.map((r) => (
        <div key={r.slot} className="sb" style={{ gap: 8 }}>
          <span className="row" style={{ gap: 6, minWidth: 0 }} title={`${r.label}：${r.why}`}>
            <Sq state={r.state} /><span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.title}</span>
            <span className="sub">{r.layer} · {(r.reasons || []).join("、")}</span>
          </span>
          {r.action === "push" ? (
            <button className="btn sm" disabled={!!busy} onClick={() => push(r.slot)}>{busy === r.slot ? "转交中…" : "缺口转知识任务"}</button>
          ) : r.action === "note" ? (
            <span className="sub" title={r.note}>待补映射</span>
          ) : (
            <span className={`chip ${r.action === "closed" ? "c-g" : "c-c"}`}>{r.task_label}</span>
          )}
        </div>
      ))}
      {rows.length > 0 && <div className="sub">转成知识任务后由平台排进补齐计划，不用另外投料。</div>}
      {error && <div className="err" role="alert">{error}</div>}
    </div>
  );
}
