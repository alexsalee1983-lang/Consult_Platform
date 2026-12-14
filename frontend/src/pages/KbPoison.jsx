import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { Loading } from "../components/common.jsx";
import { EmptyState, onEnter, PageHeader, StatusChip } from "../components/kit.jsx";
import { fmtTime } from "../localDate.js";
import { POISON_STEPS, poisonStep } from "../kbGapCopy.js";

// 五期 #632：投毒事件处置页（四期 B42 接口）。我的任务里的投毒卡点进来。
// 知识管理员核实并提处置意见；咨询业务负责人批准或驳回、处理提交过快提醒。权限与写签分离由后端判，界面只按角色出按钮、原样显示后端提示。
const FILTERS = [["", "全部"], ["frozen", "待核实"], ["proposed", "待批准"], ["notice", "提交过快提醒"], ["closed", "已关闭"]];
const PROPOSALS = [["clear", "提议清除"], ["partial", "提议部分清除"], ["restore", "提议恢复"]];
const fmt = (t) => fmtTime(t, { empty: "—" });
const tone = (s) => ({ frozen: "danger", proposed: "warn", notice: "warn", closed: "muted" }[s] || "muted");   // 六期 A89 状态签

// 六期 A192（#1435，54-v4 投毒处置）：5 步流程条（发现 → 冻结 → 核实处置 → 审批 → 记入质量事件），文案取 C26；
// 没选事件时只看流程，选了事件按状态标到哪一步（poisonStep 与后端 poison.py 状态对齐）
export function PoisonSteps({ status }) {
  const at = status ? poisonStep(status) : -1;
  return (
    <ol className="pnl pad pflow" aria-label="投毒处置流程">
      {POISON_STEPS.map((s, i) => (
        <li key={s.id} data-done={i < at ? "1" : "0"} aria-current={i === at ? "step" : undefined} title={s.text}>
          <span className={`u-chip ${i < at ? "c-g" : i === at ? "c-a" : "c-n"}`}>{s.label}</span>
        </li>
      ))}
    </ol>
  );
}

function Detail({ id, user, onChanged }) {
  const [d, setD] = useState(null);
  const [error, setError] = useState(null);
  const [note, setNote] = useState("");
  const [picked, setPicked] = useState([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const roles = user?.roles || [];
  const isAdmin = roles.includes("knowledge_admin");
  const isLead = roles.includes("project_lead");

  useEffect(() => {
    setD(null);
    setErr("");
    setPicked([]);
    api.kbPoisonDetail(id).then(setD).catch(setError);
  }, [id]);

  async function act(fn) {
    setBusy(true);
    setErr("");
    try {
      const r = await fn();
      setNote("");
      setD((x) => ({ ...x, ...r }));
      onChanged(r);
    } catch (ex) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  }

  if (!d) return <Loading error={error} />;
  const toggle = (doc) => setPicked((xs) => (xs.includes(doc) ? xs.filter((x) => x !== doc) : [...xs, doc]));
  return (
    <section className="pnl pad g10" aria-label="事件详情">
      <div className="sb"><h2 className="h2">投毒事件 #{d.id}</h2><StatusChip tone={tone(d.status)}>{d.status_label}</StatusChip></div>
      <div className="sb"><span className="sub">触发</span><span>{d.trigger_label}</span></div>
      <div className="sb"><span className="sub">范围</span><span className="mono">{d.scope_label} · {d.scope_value}</span></div>
      {d.submitter && <div className="sb"><span className="sub">提交人</span><span>{d.submitter}</span></div>}
      {d.submitter_record && (
        <div className="sb"><span className="sub">提交人记录</span>
          <span className="mono">{Object.entries(d.submitter_record).map(([k, v]) => `${k} ${v}`).join(" · ")}</span></div>
      )}
      <div className="sb"><span className="sub">受影响 / 已冻结</span><span className="mono">{d.items} / {d.frozen}</span></div>
      {d.escalated && <div className="sub">冻结已超时，咨询业务负责人也可提处置意见。</div>}
      {d.proposal && <div className="sb"><span className="sub">处置意见</span>
        <span>{d.proposal_label}（{d.proposed_by} · {fmt(d.proposed_at)}）</span></div>}
      {d.decided_by && <div className="sb"><span className="sub">处理</span><span>{d.decided_by} · {fmt(d.decided_at)}</span></div>}

      <h2 className="h2 mt6">受影响条目</h2>
      <ul className="lst">
        {(d.affected || []).map((a) => (
          <li key={a.doc_id} className="sb">
            <label className="row g6">
              {d.status === "frozen" && <input type="checkbox" checked={picked.includes(a.doc_id)} onChange={() => toggle(a.doc_id)} />}
              <span className="mono">{a.doc_id}</span><span>{a.title}</span>
            </label>
            <span className="sub">{a.derived ? "派生" : "直接"}{a.frozen ? " · 已冻结" : ""}</span>
          </li>
        ))}
        {(d.affected || []).length === 0 && <li className="sub">无</li>}
      </ul>

      {d.status === "frozen" && (isAdmin || (isLead && d.escalated)) && (
        <>
          <label className="field"><span>说明（只记长度和摘要，不存原文）</span>
            <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} /></label>
          <div className="sub">部分清除只清勾选的条目；不勾选时清除、恢复对全部受影响条目生效。</div>
          <div className="row g6 wrap">
            {PROPOSALS.map(([k, l]) => (
              <button key={k} type="button" className={k === "clear" ? "u-btn pri" : "u-btn"}
                disabled={busy || (k === "partial" && picked.length === 0)}
                onClick={() => act(() => api.kbPoisonPropose(d.id, k, k === "partial" ? picked : [], note.trim()))}>{l}</button>
            ))}
          </div>
        </>
      )}
      {d.status === "proposed" && isLead && (
        <>
          <label className="field"><span>批注</span>
            <input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} /></label>
          <div className="row g6">
            <button type="button" className="u-btn pri" disabled={busy} onClick={() => act(() => api.kbPoisonDecide(d.id, true, note.trim()))}>批准</button>
            <button type="button" className="u-btn" disabled={busy} onClick={() => act(() => api.kbPoisonDecide(d.id, false, note.trim()))}>驳回</button>
          </div>
        </>
      )}
      {d.status === "notice" && isLead && (
        <div className="row g6">
          <button type="button" className="u-btn" disabled={busy} onClick={() => act(() => api.kbPoisonNotice(d.id, "dismiss"))}>关闭提醒</button>
          <button type="button" className="u-btn pri" disabled={busy} onClick={() => act(() => api.kbPoisonNotice(d.id, "freeze"))}>转为冻结</button>
        </div>
      )}
      {err && <div className="err" role="alert">{err}</div>}
    </section>
  );
}

// #696：报告疑似投毒（知识专家、知识管理员、咨询业务负责人），提交后当场冻结该条目所在批次；从条目页“报告疑似投毒”带 ?doc= 进来
export function ReportForm({ onDone }) {
  const [docId, setDocId] = useState(() => new URLSearchParams(window.location.search).get("doc") || "");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const submit = async () => {
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const r = await api.kbPoisonReport(docId.trim(), note.trim());
      setMsg(`已报告，事件 #${r.id}：${r.status_label || "已冻结"}`);
      setNote("");
      onDone?.();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="pnl pad g8" aria-label="报告疑似投毒">
      <h2 className="h2">报告疑似投毒</h2>
      <div className="sub">发现条目被人故意写错或夹带写给 AI 的指令时报告；条目当场冻结、不进检索，等知识管理员核实。顾问请用条目“有误”反馈。</div>
      <label className="field"><span>条目编号 *</span>
        <input className="inp" value={docId} maxLength={40} placeholder="KB-…" onChange={(e) => setDocId(e.target.value)} /></label>
      <label className="field"><span>发现的疑点 *</span>
        <textarea className="inp" rows={3} value={note} maxLength={500} placeholder="写疑点，勿贴客户原文"
          onChange={(e) => setNote(e.target.value)} /></label>
      <div className="row g6">
        <button type="button" className="u-btn pri sm" disabled={busy || !docId.trim() || !note.trim()} onClick={submit}>报告并冻结</button>
        {msg && <span className="sub" role="status">{msg}</span>}
      </div>
      {err && <div className="err" role="alert">{err}</div>}
    </section>
  );
}

export default function KbPoison({ embedded = false }) {   // 六期 A143：embedded = 质量事件页的“投毒处置”页签，不重复页头
  const { user } = useAuth();
  const [status, setStatus] = useState("");
  const [list, setList] = useState(null);
  const [error, setError] = useState(null);
  // 六期 A92：任务卡链接带 ?id=，负责人点进来直接打开该事件审批
  const [sel, setSel] = useState(() => Number(new URLSearchParams(window.location.search).get("id")) || null);
  const roles = user?.roles || [];
  const canView = roles.includes("knowledge_admin") || roles.includes("project_lead");   // 知识专家只报告，不看事件列表

  const load = useCallback(() => {
    if (!canView) return;
    api.kbPoisonList(status).then((xs) => { setList(xs); setError(null); }).catch(setError);
  }, [status, canView]);
  useEffect(load, [load]);

  if (!canView) {
    return (
      <>
        <PageHeader cap="知识中心 · 所有人" title="报告疑似投毒" />
        <ReportForm />
      </>
    );
  }

  return (
    <>
      {!embedded && <PageHeader cap="知识中心 · 知识管理员、负责人" title="投毒事件处置" desc="知识管理员核实并提处置意见，另一位咨询业务负责人批准后执行" />}
      <PoisonSteps status={list?.find((i) => i.id === sel)?.status} />
      <div className="grid-main">
        <section className="pnl pad g10" aria-label="事件列表">
          <div className="u-tabs" role="tablist">
            {FILTERS.map(([k, l]) => (
              <button key={k || "all"} type="button" role="tab" aria-selected={status === k}
                className={status === k ? "on" : undefined} onClick={() => setStatus(k)}>{l}</button>
            ))}
          </div>
          {!list ? <Loading error={error} /> : list.length === 0 && !status ? (
            <EmptyState title="没有事件">疑似投毒的报告、提交过快的提醒会出现在这里，并变成“我的任务”里的卡</EmptyState>
          ) : (
            <div className="tbl-wrap">
              <table className="tbl">
                <thead><tr><th>编号</th><th>触发</th><th>范围</th><th>条目</th><th>状态</th><th>时间</th></tr></thead>
                <tbody>
                  {list.map((i) => (
                    <tr key={i.id} onClick={() => setSel(i.id)} aria-selected={i.id === sel} tabIndex={0} onKeyDown={onEnter(() => setSel(i.id))} className="rowsel">
                      <td className="mono">#{i.id}</td>
                      <td>{i.trigger_label}</td>
                      <td className="mono">{i.scope_label} · {i.scope_value}</td>
                      <td className="mono">{i.items}</td>
                      <td><StatusChip tone={tone(i.status)}>{i.status_label}{i.escalated ? "（已超时）" : ""}</StatusChip></td>
                      <td className="mono sub">{fmt(i.created_at)}</td>
                    </tr>
                  ))}
                  {list.length === 0 && <tr><td colSpan={6} className="sub">没有事件</td></tr>}
                </tbody>
              </table>
            </div>
          )}
          <div className="sub">疑似投毒的条目当场冻结、不进检索；知识管理员核实后提处置意见，另一位咨询业务负责人批准后执行。</div>
        </section>
        <div className="col g14 mw0">
          {sel != null && <Detail id={sel} user={user} onChanged={load} />}
          <ReportForm onDone={load} />
        </div>
      </div>
    </>
  );
}
