import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import { EmptyState } from "./kit.jsx";
import { DraftNotice, useDraft, useTierPersist } from "./useDraft.jsx";   // issue 2289 本地草稿

// 六期 A114 方案取舍（问答型，示意 36 ⑭）：先列已知约束（会议回流、定制项、决定记录），Agent 逐题给 2～3 个选项。
// 六期 A244（总成 v3.5 5.14.1、演示 v10 p59 取舍决策卡）：每个选项五项（做法、成本量级、周期、风险、对路线图的影响），
// 同业做法引知识条目（新标签页）；建议项 + 理由；须客户高层定 / 顾问可定（项目经理切换）；预判问答入口。
// 选定先出联动预览（将重写的目标方案章节、路线图任务数、进附录的未选项）再确认；选定后目标方案、路线图、评审 PPT 标“需更新”，
// Agent 重写稿在下方逐段采用 / 保留原文，不静默替换。规则见 backend/app/project/tradeoffs.py。
const COLS = [["text", "做法"], ["cost", "成本量级"], ["period", "周期"], ["risk", "风险"], ["roadmap", "对路线图的影响"]];
const DECIDERS = { exec: "须客户高层定", consultant: "顾问可定" };
const BADGES = [["D5", "目标方案"], ["D7", "整改建议路线图"], ["review_ppt", "评审 PPT"]];

function DecisionCard({ no, code, q, manager, qaTo, onDone, persist }) {
  const [edit, setEdit] = useState(null);          // {key, vals}
  const [rec, setRec] = useState(null);            // {key, why}
  const [pv, setPv] = useState(null);              // {key, data}
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const open = q.status === "open";
  const exec = q.decider === "exec";
  const canPick = open && (!exec || manager);
  // issue 2289：建议理由、选定理由各存一份本机草稿；选定理由恢复时先重取联动预览
  const recDraft = useDraft(`tradeoff-rec:${code}:${q.id}`, rec, rec ? { key: rec.key, why: "" } : null, persist);
  const pvVal = pv ? { key: pv.key, reason } : null;
  const whyDraft = useDraft(`tradeoff-why:${code}:${q.id}`, pvVal, pv ? { key: pv.key, reason: "" } : null, persist);
  async function run(fn) {
    setBusy(true);
    setError("");
    try {
      await fn();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  const pick = (key) => run(async () => { setPv({ key, data: await api.tradeoffPreview(code, q.id, key) }); setReason(""); });
  const restoreWhy = (v) => run(async () => { setPv({ key: v.key, data: await api.tradeoffPreview(code, q.id, v.key) }); setReason(v.reason); });
  const confirm = () => run(async () => { await api.tradeoffChoose(code, q.id, { choice: pv.key, reason: reason.trim() }); whyDraft.clear(); setPv(null); await onDone(); });
  const saveEdit = () => run(async () => {
    const o = q.options.find((x) => x.key === edit.key);
    const body = { key: edit.key };
    for (const [f] of COLS) if ((edit.vals[f] ?? "") !== (o[f] ?? "")) body[f] = edit.vals[f];
    await api.tradeoffOption(code, q.id, body);
    setEdit(null);
    await onDone();
  });
  const saveRec = () => run(async () => { await api.tradeoffRecommend(code, q.id, { key: rec.key, reason: rec.why.trim() }); recDraft.clear(); setRec(null); await onDone(); });
  const setWho = (d) => run(async () => { await api.tradeoffDecider(code, q.id, d); await onDone(); });
  return (
    <li className="card" aria-label={q.title}>
      <div className="sb"><h3 className="h3">D-{no} · {q.title}</h3>{/* issue 2035：60-v10 决策卡标题 */}
        <span>{q.decider ? <span className={`u-chip ${exec ? "c-a" : "c-c"}`}>{DECIDERS[q.decider]}</span> : <span className="u-chip c-n">未标须谁定</span>}
          {" "}<span className="sub">{open ? "待选" : `已选 ${q.choice || "自定义"}`}</span></span></div>
      {manager && (
        <div className="d-g g6 mt6">
          {Object.entries(DECIDERS).filter(([k]) => k !== q.decider).map(([k, name]) => (
            <button key={k} className="u-btn sm" disabled={busy} onClick={() => setWho(k)}>标为{name}</button>
          ))}
        </div>
      )}
      <div className="mt6"><div className="tbl-wrap">
        <table className="u-tbl">
          <thead><tr><th></th>{COLS.map(([f, name]) => <th key={f}>{name}</th>)}<th></th></tr></thead>
          <tbody>
            {q.options.map((o) => (
              <tr key={o.key} aria-label={`选项 ${o.key}`}>
                <td className="k">{o.key}{q.recommendation === o.key && <> <span className="u-chip c-g">建议</span></>}</td>
                {COLS.map(([f, name]) => (
                  <td key={f}>
                    {edit?.key === o.key
                      ? <input aria-label={name} value={edit.vals[f] ?? ""} onChange={(e) => setEdit({ ...edit, vals: { ...edit.vals, [f]: e.target.value } })} />
                      : (o[f] || "—")}
                    {f === "text" && (o.pros || o.cons) && edit?.key !== o.key && <div className="sub">利：{o.pros || "—"}　弊：{o.cons || "—"}</div>}
                    {f === "text" && o.peer?.length > 0 && edit?.key !== o.key && (
                      <div className="sub">同业做法：{o.peer.map((k) => (
                        <a key={k} className="lnk" href={`/kb/panorama?item=${encodeURIComponent(k)}`} target="_blank" rel="noreferrer">{k} </a>
                      ))}</div>
                    )}
                  </td>
                ))}
                <td>
                  {!open && q.choice === o.key && <span className="u-chip c-g">已选</span>}
                  {open && edit?.key === o.key && <>
                    <button className="u-btn sm pri" disabled={busy} onClick={saveEdit}>保存</button>
                    <button className="u-btn sm" disabled={busy} onClick={() => setEdit(null)}>取消</button>
                  </>}
                  {open && edit?.key !== o.key && <>
                    {canPick && <button className="u-btn sm" disabled={busy} onClick={() => pick(o.key)}>{exec ? "客户选定" : "选定"}</button>}
                    <button className="u-btn sm" disabled={busy} onClick={() => setEdit({ key: o.key, vals: Object.fromEntries(COLS.map(([f]) => [f, o[f] || ""])) })}>改</button>
                    {q.recommendation !== o.key && <button className="u-btn sm" disabled={busy} onClick={() => setRec({ key: o.key, why: "" })}>设为建议</button>}
                  </>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div></div>
      <div className="sub mt6">
        {q.recommendation ? `建议 ${q.recommendation}：${q.reason || "—"}` : "还没有建议项"}
        {qaTo && <> · <Link className="lnk" to={qaTo(q.id)}>预判问答</Link></>}
      </div>
      {open && exec && !manager && <div className="sub">这一项须客户高层定：方案会上表决后由项目经理记录选定。</div>}
      {open && <DraftNotice draft={recDraft.pending} what="建议理由" onRestore={() => setRec(recDraft.pending.value)} onDiscard={recDraft.clear} />}
      {open && <DraftNotice draft={whyDraft.pending} what="选定理由" onRestore={() => restoreWhy(whyDraft.pending.value)} onDiscard={whyDraft.clear} />}
      {rec && (
        <div className="d-g g6 mt6">
          <textarea aria-label="建议理由" rows={2} placeholder={`为什么建议 ${rec.key}（必填）`} value={rec.why}
            onChange={(e) => setRec({ ...rec, why: e.target.value })} />
          <div><button className="u-btn sm pri" disabled={busy || !rec.why.trim()} onClick={saveRec}>保存建议</button>
            <button className="u-btn sm" disabled={busy} onClick={() => { recDraft.clear(); setRec(null); }}>取消</button></div>
        </div>
      )}
      {pv && (
        <section className="pnl pad mt6" aria-label="联动预览">
          <div className="cap">联动预览 · 选定 {pv.key}</div>
          <ul className="lst">
            <li className="sub">目标方案：{pv.data.sections.length
              ? `按 ${pv.key} 重写 ${pv.data.sections.map((s) => `第 ${s.seq} 章 ${s.title}`).join("、")}`
              : "还没有已写的章，起草时按选定项写"}</li>
            <li className="sub">整改建议路线图：受影响任务 {pv.data.roadmap_tasks} 项，排程程序按新约束重排{pv.data.roadmap && `（${pv.data.roadmap}）`}</li>
            {(pv.data.lines || []).map((l) => <li key={l} className="sub">{l}</li>)}
            <li className="sub">附录：未选项 {pv.data.appendix.join("、")} 留痕（选定项、日期）</li>
            <li className="sub">{pv.data.badges.join("、")} 标 <span className="u-chip c-a">需更新</span>，重写稿由你逐段确认，不静默替换</li>
          </ul>
          <textarea aria-label="一句理由" rows={2} placeholder={pv.key === q.recommendation ? "可写一句理由（选填）" : `没有选建议的 ${q.recommendation}，请写理由`}
            value={reason} onChange={(e) => setReason(e.target.value)} />
          <div><button className="u-btn pri" disabled={busy} onClick={confirm}>确认选定</button>
            <button className="u-btn sm" disabled={busy} onClick={() => { whyDraft.clear(); setPv(null); }}>取消</button></div>
        </section>
      )}
      {error && <div className="sub err" role="alert">{error}</div>}
    </li>
  );
}

function Rewrite({ r, onDone }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function go(choice) {
    setBusy(true);
    setError("");
    try {
      await api.resolve(r.id, { choice });
      await onDone();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <li className="card" aria-label={`重写稿 第 ${r.seq} 章`}>
      <div className="sb"><span>目标方案第 {r.seq} 章 {r.title}</span><span className="u-chip c-a">需更新</span></div>
      <div className="d-g g6 mt6">
        <div><div className="cap">原文</div><div className="sub">{r.original || "—"}</div></div>
        <div><div className="cap">重写稿</div><div>{r.body}</div></div>
      </div>
      <div className="mt6"><button className="u-btn sm pri" disabled={busy} onClick={() => go("A")}>采用</button>
        <button className="u-btn sm" disabled={busy} onClick={() => go("B")}>保留原文</button></div>
      {error && <div className="sub err" role="alert">{error}</div>}
    </li>
  );
}

export default function Tradeoffs({ code, qaTo }) {
  const [v, setV] = useState(null);
  const persist = useTierPersist(code);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      setV(await api.tradeoffs(code));
    } catch {
      setV(null);
    }
  }, [code]);
  useEffect(() => { load(); }, [load]);
  if (!v) return null;
  const done = async () => { await load(); notifyTodos(); };
  const running = v.job.status === "queued" || v.job.status === "running";
  async function generate() {
    setError("");
    try {
      await api.tradeoffsGenerate(code);
      await load();
    } catch (e) {
      setError(e.message);
    }
  }
  return (
    <section className="pnl pad mb12" aria-label="方案取舍">
      <div className="sb"><h3 className="h3">取舍决策卡 <span className="mono sub">{v.questions.length}</span></h3>
        <button className="u-btn sm" disabled={running} onClick={generate}>{running ? "Agent 出题中…" : "请 Agent 出题"}</button></div>
      <section aria-label="已知约束" className="mt10">
        <div className="cap">已知约束</div>
        {v.constraints.length === 0 && <EmptyState title="还没有约束">启动会、中期汇报回流和访谈定下的约束会自动列在这里。</EmptyState>}
        <ul className="lst">
          {v.constraints.map((c, i) => (
            <li key={i} className="sb"><span><span className="u-chip c-n">{c.source}</span> {c.label}</span>
              <span className="sub">{c.pending ? <span className="u-chip c-a">待定</span> : c.value}</span></li>
          ))}
        </ul>
      </section>
      {BADGES.some(([k]) => v.badges?.[k]) && (
        <div className="sub mt10" aria-label="需更新">
          <span className="u-chip c-a">需更新</span> 取舍选定后：{BADGES.filter(([k]) => v.badges[k]).map(([, n]) => n).join("、")}，逐段确认后清除
        </div>
      )}
      {v.questions.length > 0 && (
        <ul className="lst mt10">
          {v.questions.map((q, i) => <DecisionCard key={q.id} no={i + 1} code={code} q={q} manager={!!v.manager} qaTo={qaTo} onDone={done} persist={persist} />)}
        </ul>
      )}
      {v.rewrites?.length > 0 && (
        <section aria-label="重写稿" className="mt10">
          <div className="cap">Agent 重写稿 · 逐段确认 · <span className="mono">{v.rewrites.length}</span></div>
          <ul className="lst">{v.rewrites.map((r) => <Rewrite key={r.id} r={r} onDone={done} />)}</ul>
        </section>
      )}
      {v.job.error && <div className="sub err" role="alert">出题失败：{v.job.error}</div>}
      {error && <div className="sub err" role="alert">{error}</div>}
      <details className="mt10">
        <summary className="sub">已定 · {v.decided.length}</summary>
        <ul className="lst">
          {v.decided.map((d) => (
            <li key={d.id} className="sb"><span>{d.title}</span>
              <span className="sub">{d.choice} {d.option}{d.reason && `（${d.reason}）`}</span></li>
          ))}
        </ul>
      </details>
      {v.appendix?.length > 0 && (
        <details className="mt10" aria-label="附录 未选项">
          <summary className="sub">附录 · 未选项留痕 · {v.appendix.length}</summary>
          <ul className="lst">
            {v.appendix.map((x) => (
              <li key={`${x.id}-${x.key}`} className="sb"><span>{x.title}：{x.key} {x.text}</span>
                <span className="sub">选定 {x.chosen} · {x.date}</span></li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
