// 六期 A130：会后离线确认表（示意 54 v4 m1-offline）——已确认会议里会上标“待定”的项，会后发客户填（Excel / 打印），
// 收回导入，顾问逐项核对后应用。导入只给建议不落库；应用逐项追加更正（会议已确认只读，A167）。
// 严格保护：建议值用占位符、客户备注不收，只能“按建议确认 / 仍待定”。会上没给建议值的项不给“按建议确认”（#1097）。
// issue 1335：逐项卡片——清单编号（C4）、“将刷新：…”影响提示；导入后 1 / 2 / 3 选当前卡、J / K 上下。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { CHOICES, initialDecisions, toApply } from "../onsiteDaily.js";
import { EmptyState, StatusChip } from "./kit.jsx";
import ClientFileBench from "./ClientFileBench.jsx";

export default function OfflineConfirm({ code, mid }) {
  const [v, setV] = useState(null);
  const [back, setBack] = useState(null);          // 导入结果（逐项建议）
  const [dec, setDec] = useState({});
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [cur, setCur] = useState(0);              // 当前卡（快捷键作用对象）
  const load = useCallback(async () => {
    try { setV(await api.meetingOffline(code, mid)); } catch (e) { setMsg(e.message || "离线确认表加载失败"); }
  }, [code, mid]);
  useEffect(() => { load(); }, [load]);

  const run = async (fn) => {
    setMsg(""); setBusy(true);
    try { await fn(); } catch (e) { setMsg(e.message || "操作失败"); } finally { setBusy(false); }
  };
  const onFile = (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    run(async () => { const r = await api.meetingOfflineImport(code, mid, f); setBack(r); setDec(initialDecisions(r.items)); setCur(0); });
  };
  const apply = () => {
    const [rows, bad] = toApply(dec);
    if (bad) { setMsg(bad); return; }
    run(async () => {
      const r = await api.meetingOfflineApply(code, mid, rows);
      setBack(null); setDec({});
      setMsg(`已应用 ${r.applied} 项，仍待定 ${r.kept} 项`);
      await load();
    });
  };
  const set = (id, patch) => setDec((d) => ({ ...d, [id]: { ...d[id], ...patch } }));
  const choicesOf = (x) => CHOICES.filter(([k]) => !(v.strict && k === "follow") && !(k === "confirm" && x.has_suggestion === false));
  const onKey = (e) => {
    if (!back?.items.length || e.target.tagName === "INPUT") return;
    const k = e.key.toLowerCase();
    if (k === "j" || k === "k") {
      e.preventDefault();
      setCur((i) => Math.min(back.items.length - 1, Math.max(0, i + (k === "j" ? 1 : -1))));
      return;
    }
    const n = ["1", "2", "3"].indexOf(k);
    const x = back.items[cur];
    const key = n >= 0 && x && CHOICES[n][0];
    if (key && choicesOf(x).some(([c]) => c === key)) { e.preventDefault(); set(x.item_id, { choice: key }); }
  };

  if (!v) return msg ? <div className="note-amber">{msg}</div> : null;
  const strict = v.strict;
  return (
    <section className="pnl pad mt6" aria-label="离线确认表">
      <div className="row g14">
        <b>离线确认表 · {v.items.length} 项待定</b>
        <span className="sub">只含会前打标“会后确认”和会上标“待定”的项；会后发客户填，收回导入，逐项核对后应用</span>
      </div>
      <ClientFileBench code={code} kind="offline" title="离线确认表" fileRef={mid} importable={false}
        disabled={busy || !v.items.length} exportLabel="导出 Excel（自动登记）" onExport={() => api.meetingOfflineExcel(code, mid)}>
        <label className="u-btn sm">
          导入回填表
          <input type="file" accept=".xlsx" hidden disabled={busy || !v.items.length} aria-label="导入客户回填的离线确认表" onChange={onFile} />
        </label>
      </ClientFileBench>
      {strict && <div className="sub">严格保护：建议值用占位符，客户备注不收，只能按建议确认或仍待定。</div>}
      {msg && <div className="note-amber mt6" role="status">{msg}</div>}
      {!v.items.length && <EmptyState title="没有待定项">会上都已确认，或待定项已经应用过离线回填。</EmptyState>}
      {!back && v.items.length > 0 && (
        <div aria-label="待回填项">
          {v.items.map((x) => (
            <div key={x.id} className="fbc">
              <div className="fi">{x.ref || x.category}</div>
              <div><b>{x.label}</b> <StatusChip>{x.category_name}</StatusChip>
                {x.suggested && <div className="sub">建议：{x.suggested}</div>}
                {x.impact && <div className="imp">将刷新：{x.impact}</div>}</div>
              <span />
            </div>
          ))}
        </div>
      )}
      {back && (
        <>
          {(back.missing.length > 0 || back.added > 0) && (
            <div className="sub mt6">客户没填 {back.missing.length} 项{back.added > 0 && `，表外新加 ${back.added} 行（不处理，需要时电话确认）`}</div>
          )}
          <div aria-label="逐项核对" tabIndex={0} onKeyDown={onKey}>
            {back.items.map((x, i) => {
              const d = dec[x.item_id] || {};
              return (
                <div key={x.item_id} className={`fbc${i === cur ? " cur" : ""}`} aria-current={i === cur || undefined} onClick={() => setCur(i)}>
                  <div className="fi">{x.ref || "—"}</div>
                  <div>
                    <div><b>{x.label}</b> <StatusChip>{x.category_name}</StatusChip></div>
                    <div className="sub">建议：{x.suggested || "—"} · 客户回填：{x.answer || "未填"}{x.note && `，${x.note}`}</div>
                    {x.impact && <div className="imp">将刷新：{x.impact}</div>}
                    {d.choice === "follow" && (
                      <input className="inp f1 mt6" value={d.value || ""} aria-label={`改后内容：${x.label}`} placeholder="改后内容"
                        onChange={(e) => set(x.item_id, { value: e.target.value })} />
                    )}
                  </div>
                  <div className="row g14" role="group" aria-label={`处理：${x.label}`}>
                    {choicesOf(x).map(([k, label]) => (
                      <button key={k} type="button" className={`u-btn sm${d.choice === k ? " on" : ""}`} aria-pressed={d.choice === k}
                        data-kbd={CHOICES.findIndex(([c]) => c === k) + 1} onClick={() => set(x.item_id, { choice: k })}>{label}</button>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
          <div className="row g14 mt6">
            <span className="sub">点卡片或 J / K 选中，1 / 2 / 3 选处理</span>
            <span className="f1" />
            <button type="button" className="u-btn sm" onClick={() => { setBack(null); setDec({}); }}>放弃本次导入</button>
            <button type="button" className="u-btn pri" disabled={busy || !back.items.length} onClick={apply}>应用回流</button>
          </div>
        </>
      )}
    </section>
  );
}
