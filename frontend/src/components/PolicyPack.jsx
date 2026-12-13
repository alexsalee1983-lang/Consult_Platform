import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { EmptyState } from "./kit.jsx";
import { delivTo } from "../cockpit/navTree.js";

// 六期 A116 制度包清单（54-v4 m4-policy；#1196 接上前端）：逐份来源、状态、客户批注数、四件套检查；
// 从制度库加、删（写理由）、改名都走定制项，项目经理确认后生效；超合同份数自动起变更单候选；
// 导入客户批注 Word，Agent 后台按批注回改，与其他交付件冲突的批注留人定。规则见 backend/app/project/policy_pack.py。
const STATE_CLS = { client_ok: "c-g", reviewed: "c-g", revised: "c-a", conflict: "c-a", failed: "c-r", revising: "c-c" };
const SYNC = { client: "按客户改", keep: "保持原文" };

function FileRow({ code, f, onDone, setError }) {
  const [mode, setMode] = useState("");   // remove / rename
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  async function run(fn) {
    setBusy(true);
    setError("");
    try {
      await fn();
      setMode("");
      setText("");
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const fp = f.four_piece;
  return (
    <>
      <tr>
        <td>{f.title}<div className="sub">{f.tier}{f.action && ` · ${f.action}`}</div></td>
        <td className="sub">{f.source}</td>
        <td><span className={`u-chip ${STATE_CLS[f.status] || "c-n"}`}>{f.status_name || "待起草"}</span></td>
        <td className="sub">{f.comments.total ? `${f.comments.total} 条${f.comments.conflict ? ` · 冲突 ${f.comments.conflict}` : ""}` : "—"}</td>
        <td className="sub">{!fp || !fp.required ? "—" : fp.ok ? "齐" : `缺 ${fp.missing.join("、")}`}</td>
        <td>
          {f.id ? (
            <span className="row">
              {f.status === "revised" && <button className="u-btn sm" disabled={busy}
                onClick={() => run(() => api.policyPackFile(code, f.id, "mark", { state: "reviewed" }))}>回改已审</button>}
              {f.status !== "client_ok" && <button className="u-btn sm" disabled={busy}
                onClick={() => run(() => api.policyPackFile(code, f.id, "mark", { state: "client_ok" }))}>客户已认可</button>}
              <button className="u-btn sm" disabled={busy} onClick={() => { setMode("rename"); setText(f.title); }}>改名</button>
              <button className="u-btn sm" disabled={busy} onClick={() => { setMode("remove"); setText(""); }}>删</button>
            </span>
          ) : <span className="sub">起草后可改</span>}
        </td>
      </tr>
      {mode && (
        <tr>
          <td colSpan={6}>
            <span className="row">
              <input aria-label={mode === "remove" ? "删除理由" : "新名称"} value={text} className="w-fill"
                placeholder={mode === "remove" ? "删掉这份制度的理由（必填，项目经理确认后生效）" : "新名称"}
                onChange={(e) => setText(e.target.value)} />
              <button className="u-btn pri" disabled={busy || !text.trim()} onClick={() => run(() =>
                api.policyPackFile(code, f.id, mode, mode === "remove" ? { reason: text.trim() } : { title: text.trim() }))}>
                {mode === "remove" ? "提交删除" : "保存"}</button>
              <button className="u-btn sm" disabled={busy} onClick={() => setMode("")}>取消</button>
            </span>
          </td>
        </tr>
      )}
      {f.conflicts.map((c) => (
        <tr key={c.id}>
          <td colSpan={6}>
            <span className="row">
              <span className="u-chip c-a">批注待你定</span>
              <span className="w-fill">{c.text}
                {c.conflict && <span className="sub">（与 {c.conflict.deliverable} 冲突：现写 {c.conflict.current}，客户要 {c.conflict.ask}）</span>}</span>
              {Object.entries(SYNC).map(([k, name]) => (
                <button key={k} className="u-btn sm" disabled={busy}
                  onClick={() => run(() => api.policyPackDecide(code, f.id, c.id, k))}>{name}</button>
              ))}
            </span>
          </td>
        </tr>
      ))}
    </>
  );
}

export default function PolicyPack({ code }) {
  const [v, setV] = useState(null);
  const [loadError, setLoadError] = useState("");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState("");
  const load = useCallback(async () => {
    try {
      setV(await api.policyPack(code));
      setLoadError("");
    } catch (e) {
      setV(null);
      setLoadError(e.message);
    }
  }, [code]);
  useEffect(() => { load(); }, [load]);
  if (!v) return loadError ? <div className="pnl pad sub">{loadError}</div> : null;
  async function act(fn, msg) {
    setBusy(true);
    setError("");
    setNote("");
    try {
      const r = await fn();
      setNote(msg(r));
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const queued = (r) => `已提交 ${r.items.length} 项，项目经理确认后生效`;
  const k = v.contract;
  return (
    <section className="pnl pad mb12" aria-label="制度包清单">
      <div className="sb"><span className="cap">制度包 · <span className="mono">{v.files.length}</span> 份
        {k.limit != null && <span className="sub">（合同约定 {k.limit} 份）</span>}</span>
        <Link className="u-btn sm" to={delivTo(code, "D6")}>去制度包工作台</Link></div>
      {k.over && <div className="sub mt8" role="status"><span className="u-chip c-a">超合同份数</span> {k.text}</div>}
      {!v.built && <div className="sub mt8">清单按当前条件预览，起草后逐份生效。</div>}
      {v.files.length === 0 ? <EmptyState title="还没有制度">从下面的制度库加，或自定文件名加。</EmptyState> : (
        <div className="mt8"><div className="tbl-wrap">
          <table className="tbl">
          <thead><tr><th>制度</th><th>来源</th><th>状态</th><th>客户批注</th><th>四件套</th><th>操作</th></tr></thead>
          <tbody>{v.files.map((f) => <FileRow key={f.id ?? f.file_key} code={code} f={f} onDone={load} setError={setError} />)}</tbody>
          </table>
        </div></div>
      )}
      {v.pending.length > 0 && (
        <div className="sub mt8">待项目经理确认：{v.pending.map((p) => `${p.action}《${p.title}》`).join("、")}</div>
      )}
      <div className="row wrap mt10">
        {v.library.length > 0 && (
          <select aria-label="从制度库加" value="" disabled={busy}
            onChange={(e) => e.target.value && act(() => api.policyPackAdd(code, { file_key: e.target.value }), queued)}>
            <option value="">从制度库加…</option>
            {v.library.map((l) => <option key={l.file_key} value={l.file_key}>{l.title}（{l.tier}）</option>)}
          </select>
        )}
        <input aria-label="自定文件名" placeholder="自定文件名加" value={title} onChange={(e) => setTitle(e.target.value)} />
        <button className="u-btn sm" disabled={busy || !title.trim()}
          onClick={() => act(() => api.policyPackAdd(code, { title: title.trim() }), (r) => { setTitle(""); return queued(r); })}>加</button>
        <label className="u-btn sm">导入客户批注 Word
          <input type="file" accept=".docx" hidden aria-label="导入客户批注 Word" disabled={busy}
            onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) act(() => api.policyPackComments(code, file),
              (r) => `读到批注 ${r.comments} 条，涉及 ${r.files} 份；Agent 回改 ${r.queued} 份，待你定 ${r.conflicts} 条${r.unmatched ? `，未对上 ${r.unmatched} 条` : ""}`); }} />
        </label>
      </div>
      {note && <div className="sub mt8" role="status">{note}</div>}
      {error && <div className="sub err" role="alert">{error}</div>}
    </section>
  );
}
