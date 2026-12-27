import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { LoadFail } from "./common.jsx";
import { DraftNotice, useDraft, useTierPersist } from "./useDraft.jsx";   // issue 2289 本地草稿

// #1363 ②（54-v4 f-handover）：交付设置 › 团队与转交 › 转交。项目经理选交出人、接手人 → Agent 生成交接摘要草稿（可改）
// → 一并转交待办、交付件主写、访谈场次 → 确认转交。成员只看转交记录。
export default function Handover({ code }) {
  const { user } = useAuth();
  const [members, setMembers] = useState(null);
  const [rows, setRows] = useState([]);
  const [failed, setFailed] = useState(false);
  const [pick, setPick] = useState({ from_user: "", to_user: "" });
  const [draft, setDraft] = useState(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  // 草稿连同转交草稿一起存（刷新后 draft 已丢），恢复时接着改摘要；转交草稿已失效时确认会报错提示
  const local = useDraft(`handover:${code}`, draft ? { draft, text } : null, draft ? { draft, text: draft.summary } : null,
    useTierPersist(code));
  const load = useCallback(() => Promise.all([api.members(code), api.handovers(code)])
    .then(([m, h]) => { setMembers(m); setRows(h.items); setFailed(false); }).catch(() => setFailed(true)), [code]);
  useEffect(() => { load(); }, [load]);

  if (failed) return <LoadFail what="转交" onRetry={load} />;
  if (!members) return null;
  const manager = members.some((m) => m.username === user?.username && m.project_role === "manager");
  const name = (u) => members.find((m) => m.username === u)?.display_name || u;

  async function run(fn) {
    setBusy(true); setError(""); setMsg("");
    try { await fn(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  const start = () => run(async () => { const h = await api.draftHandover(code, pick); setDraft(h); setText(h.summary); });
  const confirm = () => run(async () => {
    const h = await api.confirmHandover(code, draft.id, text);
    local.clear(); setDraft(null); setMsg(`已转交给${name(h.to_user)}`); load();
  });

  const pickSel = (k, label) => (
    <select aria-label={label} value={pick[k]} onChange={(e) => setPick({ ...pick, [k]: e.target.value })}>
      <option value="">{label}</option>
      {members.map((m) => <option key={m.username} value={m.username}>{m.display_name}</option>)}
    </select>
  );
  return (
    <section className="pnl pad" aria-label="转交">
      <div className="row wrap"><b>转交</b><span className="sub ml6">有人调去其他项目，手上的工作一键交给新人；交接摘要由 Agent 生成</span></div>
      {manager && <DraftNotice draft={local.pending} what="交接摘要" onRestore={() => { setDraft(local.pending.value.draft); setText(local.pending.value.text); }}
        onDiscard={local.clear} />}
      {manager && !draft && (
        <div className="row wrap mt8">
          {pickSel("from_user", "交出人")}{pickSel("to_user", "接手人")}
          <button type="button" className="u-btn sm" disabled={busy || !pick.from_user || !pick.to_user || pick.from_user === pick.to_user}
            onClick={start}>生成交接摘要</button>
        </div>
      )}
      {draft && (
        <div className="mt8" role="group" aria-label="交接摘要">
          <div className="sub">{name(draft.from_user)} → {name(draft.to_user)} · 交接摘要{draft.by_agent ? "（Agent 草稿，可改）" : "（按清单生成，可改）"}</div>
          <textarea aria-label="交接摘要正文" rows={4} value={text} onChange={(e) => setText(e.target.value)} maxLength={2000} />
          <div className="sub mt8">一并转交：待办 {draft.counts.todos} 条 · 交付件主写 {draft.counts.deliverables} 份 · 访谈场次 {draft.counts.interviews}</div>
          <div className="row wrap mt8">
            <button type="button" className="u-btn sm" disabled={busy || !text.trim()} onClick={confirm}>确认转交</button>
            <button type="button" className="u-btn sm" onClick={() => { local.clear(); setDraft(null); }}>取消</button>
          </div>
        </div>
      )}
      {rows.length > 0 && (
        <ul className="mt8">
          {rows.map((h) => (
            <li key={h.id} className="sub">
              {name(h.from_user)} → {name(h.to_user)} · {h.status === "done" ? "已转交" : "草稿"} · 待办 {h.counts.todos} · 主写 {h.counts.deliverables}
            </li>
          ))}
        </ul>
      )}
      {msg && <div className="sub mt8" role="status">{msg}</div>}
      {error && <div className="err mt8" role="alert">{error}</div>}
    </section>
  );
}
