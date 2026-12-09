// 六期 A128：会议四页签通用组件——会议模式 / 纪要 / 回收 / 意见（示意 47“会议页固定四页签”）。
// 启动会、中期汇报、方案评审、结项、例会共用：按 kind 取本项目同类最近一场会，后端只用 A103 接口
// （app/api/meetings.py）。顾问开会的顺序：会议模式逐项点“确认 / 改为… / 待定”→ 纪要（会上已定成骨架，
// 可导入纪要由 Agent 预填 ◆ 待核对）→ 回收（看影响预览，项目经理确认后程序刷新下游）→ 意见（改了什么、去哪了）。
// 只放人要做的事；Agent 的预填只以“待核对”标记出现，不展示后台过程。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { can } from "../allowed.js";
import { EmptyState, StatusChip } from "./kit.jsx";
import { LoadFail, Loading } from "./common.jsx";
import OfflineConfirm from "./OfflineConfirm.jsx";

const TABS = [["live", "会议模式"], ["min", "纪要"], ["back", "回收"], ["op", "意见"]];
const FIX = "Z";                // 六期 A167：已开的会追加的更正（不计入会上进度）
const JOB = { queued: "排队中", running: "Agent 预填中", done: "已预填，回会议模式核对 ◆ 项", failed: "预填失败" };

// 会上已定（确认 / 改为…）、会后（待定）、未点、Agent 预填待核对
export function tally(all = []) {
  const items = all.filter((i) => i.category !== FIX);
  const n = (f) => items.filter(f).length;
  return {
    total: items.length,
    done: n((i) => i.result === "confirm" || i.result === "change"),
    pending: n((i) => i.result === "pending"),
    open: n((i) => !i.result),
    drafts: n((i) => i.draft),
  };
}

function Meter({ t }) {
  const seg = [["已定", t.done, "var(--ok)"], ["待定", t.pending, "var(--amber)"]];
  return (
    <div aria-label="会上进度" className="mw-m">
      <div className="bar" style={{ display: "flex", height: 6 }}>
        {seg.map(([k, v, c]) => v > 0 && <i key={k} title={`${k} ${v}`} style={{ width: `${(v / (t.total || 1)) * 100}%`, background: c }} />)}
      </div>
      <div className="sub" style={{ marginTop: 4 }}>已定 {t.done} · 待定 {t.pending} · 未点 {t.open} / 共 {t.total}</div>
    </div>
  );
}

function ItemRow({ it, big, locked, onMark }) {
  const [edit, setEdit] = useState(false);
  const [val, setVal] = useState(it.value || "");
  const shown = it.result === "change" ? it.value : it.suggested;
  return (
    <li data-item={it.id} style={{ display: "grid", gridTemplateColumns: "90px 1fr auto", gap: 10, alignItems: "start", fontSize: big ? "var(--fs-3)" : undefined }}>
      <span className="chip c-n">{it.category} {it.category_name}</span>
      <div>
        <b>{it.label}</b>{it.draft && <> <StatusChip tone="meeting" title="Agent 从纪要预填，点一次即核对">◆ 待核对</StatusChip></>}
        <div style={{ marginTop: 2 }}>{shown || <span className="sub">（无建议值）</span>}</div>
        <div className="sub">{it.source ? `来源：${it.source}` : "待补来源"}{it.result && ` · ${it.result_name}`}</div>
        {edit && (
          <div style={{ marginTop: 6, display: "flex", gap: 6, alignItems: "flex-start" }}>
            <textarea className="inp f1" rows={2} value={val} placeholder="会上改为…" aria-label={`改为：${it.label}`}
              onChange={(e) => setVal(e.target.value)} />
            <button type="button" className="btn sm" disabled={!val.trim()}
              onClick={async () => { if (await onMark(it, "change", val.trim())) setEdit(false); }}>保存</button>
            <button type="button" className="btn sm" onClick={() => setEdit(false)}>取消</button>
          </div>
        )}
      </div>
      {!locked && (
        <span style={{ display: "flex", gap: 4 }}>
          <button type="button" className={`btn sm${it.result === "confirm" && !it.draft ? " on" : ""}`} onClick={() => onMark(it, "confirm")}>确认</button>
          <button type="button" className={`btn sm${it.result === "change" && !it.draft ? " on" : ""}`} onClick={() => setEdit(true)}>改</button>
          <button type="button" className={`btn sm${it.result === "pending" && !it.draft ? " on" : ""}`} onClick={() => onMark(it, "pending")}>待定</button>
        </span>
      )}
    </li>
  );
}

function Live({ m, t, locked, onMark }) {
  const [big, setBig] = useState(false);
  return (
    <>
      <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", marginBottom: 8 }}>
        <Meter t={t} />
        <span className="sub">投屏逐项确认；改过的标“改为…”自动进纪要，待定的会后进回收。</span>
        <span className="f1" />
        <button type="button" className="btn sm" onClick={() => setBig(!big)}>{big ? "字号 A−" : "字号 A+"}</button>
      </div>
      <ul className="lst" aria-label="请您确认">
        {m.items.map((it) => <ItemRow key={`${it.id}-${it.result}-${it.draft}`} it={it} big={big} locked={locked} onMark={onMark} />)}
      </ul>
      <div className="sub mt8">本页内容为差距分析咨询的工作安排，不构成测评或认证结论。</div>
    </>
  );
}

// 六期 A167：已开的会只读，纪要只能追加更正；原确认项不动，更正单列留痕
function Corrections({ m, fixes, onCorrect }) {
  const [text, setText] = useState("");
  const [target, setTarget] = useState("");
  const add = async () => {
    if (await onCorrect(text.trim(), target ? Number(target) : null)) { setText(""); setTarget(""); }
  };
  return (
    <>
      <h4 style={{ margin: "10px 0 4px" }}>三、追加更正（{fixes.length}）</h4>
      <ul className="lst" aria-label="更正记录">
        {fixes.map((i) => <li key={i.id}><b>{i.label}</b>：{i.value}<span className="sub"> · {i.decided_by}</span></li>)}
        {!fixes.length && <li className="sub">没有更正</li>}
      </ul>
      <div aria-label="追加更正" style={{ display: "flex", gap: 6, alignItems: "flex-start", marginTop: 6, flexWrap: "wrap" }}>
        <select className="inp" value={target} aria-label="更正哪一项" onChange={(e) => setTarget(e.target.value)}>
          <option value="">纪要整体</option>
          {m.items.map((i) => <option key={i.id} value={i.id}>{i.label}</option>)}
        </select>
        <textarea className="inp w-l" rows={2} value={text} placeholder="会已开完，确认项只读；有出入在这里追加更正"
          aria-label="更正内容" onChange={(e) => setText(e.target.value)} />
        <button type="button" className="btn sm" disabled={!text.trim()} onClick={add}>追加更正</button>
      </div>
    </>
  );
}

function Minutes({ code, m, t, locked, setErr, fixes, onCorrect }) {
  const [job, setJob] = useState(null);
  const refresh = useCallback(() => api.meetingMinutesState(code, m.id).then(setJob).catch(() => {}), [code, m.id]);   // 可忽略：只是纪要回填进度的轮询，取不到下次刷新或手动导入时会再取
  useEffect(() => { refresh(); }, [refresh]);
  const upload = async (f) => {
    if (!f) return;
    setErr("");
    try { await api.meetingMinutes(code, m.id, f); await refresh(); } catch (e) { setErr(e.message || "导入失败"); }
  };
  const done = m.items.filter((i) => i.result === "confirm" || i.result === "change");
  const after = m.items.filter((i) => i.result === "pending");
  return (
    <>
      <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap", marginBottom: 8 }}>
        <span className="sub">会上已定的自动成纪要骨架；有手记或客户纪要可导入，Agent 预填的项标 ◆ 待核对。</span>
        <span className="f1" />
        {!locked && (
          <label className="btn sm">导入会议纪要
            <input type="file" hidden accept=".docx,.txt,.md,.pdf" aria-label="导入会议纪要" onChange={(e) => upload(e.target.files?.[0])} />
          </label>
        )}
      </div>
      {job?.status && <div className={job.status === "failed" ? "note-amber" : "sub"}>纪要预填：{JOB[job.status] || job.status}{job.error && ` · ${job.error}`}</div>}
      {t.drafts > 0 && <div className="note-amber" style={{ margin: "6px 0" }}>◆ 待核对 {t.drafts} 项：回“会议模式”逐项点一次即核对。</div>}
      <h4 style={{ margin: "10px 0 4px" }}>一、会上已确认（{done.length}）</h4>
      <ul className="lst" aria-label="纪要骨架">
        {done.map((i) => <li key={i.id}><b>{i.label}</b>：{i.result === "change" ? i.value : i.suggested}{i.result === "change" && <span className="sub">（会上改）</span>}</li>)}
        {!done.length && <li><EmptyState title="会上还没有确认项">回“会议模式”逐项点“确认”或“改为…”。</EmptyState></li>}
      </ul>
      <h4 style={{ margin: "10px 0 4px" }}>二、会后确认事项（{after.length}）</h4>
      <ul className="lst" aria-label="会后确认事项">
        {after.map((i) => <li key={i.id}><b>{i.label}</b><span className="sub"> · 会后由客户书面确认，进回收</span></li>)}
        {!after.length && <li className="sub">没有待定项</li>}
      </ul>
      {locked && <Corrections m={m} fixes={fixes} onCorrect={onCorrect} />}
    </>
  );
}

function Back({ code, m, t, pv, locked, onConfirm }) {
  const blocked = !pv || pv.unmarked > 0 || pv.drafts > 0;
  const groups = {};
  (pv?.effects || []).forEach((e) => { const k = e.kind === "event" ? "下游刷新" : e.kind === "stale" ? "交付件需更新" : "变更单候选"; (groups[k] ||= []).push(e); });
  return (
    <>
      <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", marginBottom: 8 }}>
        <Meter t={t} />
        <span className="f1" />
        {locked
          ? <StatusChip tone="ok">已确认{m.confirmed_by && ` · ${m.confirmed_by}`}</StatusChip>
          : can(m, "confirm")
            ? <button type="button" className="btnp" disabled={blocked} onClick={onConfirm}>确认并刷新下游</button>
            : <StatusChip tone="info">{blocked ? "只有项目经理能确认" : "已点完，等项目经理确认"}</StatusChip>}
      </div>
      {!locked && pv && (pv.unmarked > 0 || pv.drafts > 0) && (
        <div className="note-amber">还有 {pv.unmarked} 项未点{pv.drafts > 0 && `、${pv.drafts} 项 ◆ 待核对`}，处理完才能确认。</div>
      )}
      <div className="sub" style={{ margin: "8px 0" }}>{locked ? "已刷新的下游：" : "确认后将刷新（预览，不落库）："}只有项目经理能确认。</div>
      {Object.entries(groups).map(([k, list]) => (
        <div key={k} className="mt6">
          <StatusChip tone={k === "下游刷新" ? "info" : "warn"}>{k} {list.length}</StatusChip>
          <ul className="lst">{list.map((e, n) => <li key={n}>{e.text}</li>)}</ul>
        </div>
      ))}
      {pv && !pv.effects.length && <EmptyState title="没有需要刷新的下游">本次确认只改纪要本身，可以直接确认。</EmptyState>}
      {locked && t.pending > 0 && <OfflineConfirm code={code} mid={m.id} />}{/* 六期 A130：会后离线确认表 */}
    </>
  );
}

function Opinions({ m, pv }) {
  const rows = m.items.filter((i) => i.result === "change" || i.result === "pending");
  const fx = (key) => (pv?.effects || []).filter((e) => e.item === key || (e.items || []).includes(key));
  if (!rows.length) return <EmptyState title="客户没有提出修改或待定意见">逐项都已认可，回“回收”页签确认即可。</EmptyState>;
  return (
    <div className="tbl-wrap">
    <table aria-label="意见去向" style={{ width: "100%", borderCollapse: "collapse" }}>
      <thead><tr><th align="left">意见</th><th align="left">内容</th><th align="left">去向</th></tr></thead>
      <tbody>
        {rows.map((i) => (
          <tr key={i.id} style={{ borderTop: "1px solid var(--ln)" }}>
            <td>{i.label}</td>
            <td>{i.result === "change" ? i.value : <span className="sub">待定</span>}</td>
            <td>{fx(i.key).map((e, n) => <div key={n}><StatusChip tone={e.kind === "change_order" ? "warn" : "info"}>{e.kind === "change_order" ? "变更单候选" : e.kind === "stale" ? "需更新" : "下游"}</StatusChip> <span className="sub">{e.text}</span></div>)}
              {!fx(i.key).length && <span className="sub">只进纪要</span>}</td>
          </tr>
        ))}
      </tbody>
    </table>
    </div>
  );
}

export default function MeetingTabs({ code, kind, title, onChanged }) {
  const [m, setM] = useState(undefined);       // undefined 加载中，null 还没开会
  const [tab, setTab] = useState("live");
  const [pv, setPv] = useState(null);
  const [err, setErr] = useState("");
  const load = useCallback(async () => {
    try {
      const { items } = await api.meetings(code);
      const hit = items.filter((x) => x.kind === kind).sort((a, b) => b.id - a.id)[0];
      setM(hit ? await api.meeting(code, hit.id) : null);
    } catch (e) { setErr(e.message || "加载失败"); }
  }, [code, kind]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!m || (tab !== "back" && tab !== "op")) return;
    api.meeting(code, m.id).then((r) => setM({ ...r })).catch(() => {});   // 可忽略：切页签时顺带刷新，已有数据仍在；真正的失败由下一行预览报错
    api.meetingPreview(code, m.id).then(setPv).catch((e) => setErr(e.message || "预览失败"));
  }, [tab, code, m?.id]);   // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    setErr("");
    try { const r = await api.openMeeting(code, kind); setM(r.items ? r : await api.meeting(code, r.id)); }
    catch (e) { setErr(e.message || "开会失败"); }
  };
  const onMark = async (it, result, value = "") => {
    setErr("");
    try {
      const r = await api.markMeetingItem(code, m.id, it.id, result, value);
      setM((cur) => ({ ...cur, items: cur.items.map((x) => (x.id === r.id ? r : x)) }));
      return true;
    } catch (e) { setErr(e.message || "保存失败"); return false; }
  };
  const onCorrect = async (text, itemId) => {
    setErr("");
    try {
      const r = await api.correctMeeting(code, m.id, text, itemId);
      setM((cur) => ({ ...cur, items: [...cur.items, r] }));
      return true;
    } catch (e) { setErr(e.message || "更正失败"); return false; }
  };
  const onConfirm = async () => {
    setErr("");
    try { await api.confirmMeeting(code, m.id); setM({ ...(await api.meeting(code, m.id)) }); onChanged?.(); }
    catch (e) { setErr(e.message || "确认失败"); }
  };

  const name = title || m?.kind_name || "会议";
  if (m === undefined) return err ? <LoadFail what={name} onRetry={() => { setErr(""); load(); }} /> : <Loading inline />;
  if (m === null) {
    return (
      <EmptyState title={`还没有${name}`} action={<button type="button" className="btnp" onClick={start}>开始会议</button>}>
        开会时在“会议模式”投屏逐项确认，会后在“回收”确认并刷新下游。{err && <div className="note-amber">{err}</div>}
      </EmptyState>
    );
  }
  const t = tally(m.items);
  const locked = m.status !== "open";
  const fixes = m.items.filter((i) => i.category === FIX);
  const base = { ...m, items: m.items.filter((i) => i.category !== FIX) };
  const count = { live: `${t.done + t.pending}/${t.total}`, min: t.done, back: t.pending, op: base.items.filter((i) => i.result === "change").length };
  return (
    <section aria-label={`${name} · 会议`}>
      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }}>
        <b>{name}</b>
        <StatusChip tone={locked ? "ok" : "meeting"}>{locked ? "已确认" : "回流中"}</StatusChip>
      </div>
      <div className="tabs" role="tablist" style={{ marginBottom: 12 }}>
        {TABS.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
            {label} <span className="sub">{count[k]}</span>
          </button>
        ))}
      </div>
      {err && <div className="note-amber" style={{ marginBottom: 8 }}>{err}</div>}
      {tab === "live" && <Live m={base} t={t} locked={locked} onMark={onMark} />}
      {tab === "min" && <Minutes code={code} m={base} t={t} locked={locked} setErr={setErr} fixes={fixes} onCorrect={onCorrect} />}
      {tab === "back" && <Back code={code} m={base} t={t} pv={pv} locked={locked} onConfirm={onConfirm} />}
      {tab === "op" && <Opinions m={base} pv={pv} />}
    </section>
  );
}
