// 六期 A128：会议四页签通用组件——会议模式 / 纪要 / 回收 / 意见（示意 47“会议页固定四页签”）。
// 启动会、中期汇报、方案评审、结项、例会共用：按 kind 取本项目同类最近一场会，后端只用 A103 接口
// （app/api/meetings.py）。顾问开会的顺序：会议模式逐项点“确认 / 改为… / 待定”→ 纪要（会上已定成骨架，
// 可导入纪要由 Agent 预填 ◆ 待核对）→ 回收（看影响预览，项目经理确认后程序刷新下游）→ 意见（改了什么、去哪了）。
// 只放人要做的事；Agent 的预填只以“待核对”标记出现，不展示后台过程。
// #1146：中期汇报（发现逐条 接受 / 补证 / 改措辞）、方案评审（评审意见逐条处理）各有自己的回流接口，
// 由 src 适配（MIDTERM / REVIEW），四页签与启动会同一套；结项汇报会、月度例会走 A103 通用接口（kind closing / monthly）。
import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router";
import { api } from "../api.js";
import { can } from "../allowed.js";
import { EmptyState, StatusChip } from "./kit.jsx";
import { LoadFail, Loading } from "./common.jsx";
import OfflineConfirm from "./OfflineConfirm.jsx";
import RelLink from "./RelLink.jsx";
import StrictCards from "./StrictCards.jsx";
import { MeetingPrep, MeetingRecorder, OfflineDialog, ReflowPreview, Revision, StageBar, StrictBar } from "./MeetingStages.jsx";
import { ImportButton } from "./ImportPanel.jsx";
import { phaseOf, planDate, revision, stagesOf } from "../meetingStages.js";
import { MeetingRing } from "./StepHero.jsx";

const TABS = [["live", "会议模式"], ["min", "纪要"], ["back", "回收"], ["op", "意见"]];
const FIX = "Z";                // 六期 A167：已开的会追加的更正（不计入会上进度）
const NOTE = "W";               // issue 1231：会上记录（我方笔记本，不投屏、不计入会上进度）
const side = (i) => i.category === FIX || i.category === NOTE;
const LIVE_TABS = [["ask", "请您确认"], ["ag", "议程投屏"], ["rec", "会上记录"]];
// 主持提示（54-v4 HOST）：新手默认展开；只讲做法，不出具测评或认证结论
const NO3 = "① 记意见：“我们记下来，会后书面回复您。” ② 转补证：“请您会后提供相关材料，我们据此复核。” ③ 记为变更：“这超出了本次范围，我们登记一条变更，评估后给您书面意见。”";
const HOSTS = {
  启动会: ["介绍双方；说明今天要定几件事、哪些会后书面确认；本项目做差距分析与整改建议，不出测评结论。",
    "“第 N 项，我们建议……，您看是否确认？”同意点“确认”，改了点“改”，改过的自动进纪要。"],
  中期汇报会: ["说明今天是差距分析初判汇报，强调不是测评结论。", "先讲依据（事实编号），再请确认结论；客户有异议先问依据，不当场改判。"],
  方案评审会: ["说明今天要客户拍板取舍点，制度包不逐条评、会后书面批注。", "“这一项我们建议……理由是……您倾向哪一个？”决定当场点“接受”。"],
  结项汇报会: ["一句话讲清做了什么、交了什么；本汇报为差距分析与整改建议，不构成测评或认证结论。", "验收对照逐条念合同原文和对应交付件，“这一项是否确认验收？”"],
  月度例会: ["开场直接给本月一句话结论：按计划 / 延期几天、为什么。", "逾期项先说影响，再请定新期限和责任人。"],
};
const CHOICES = [["confirm", "确认", false], ["change", "改", true], ["pending", "待定", false]];
const JOB = { queued: "排队中", running: "Agent 预填中", done: "已预填，回会议模式核对 ◆ 项", failed: "预填失败" };

// 会上已定（确认 / 改为…）、会后（待定）、未点、Agent 预填待核对
export function tally(all = []) {
  const items = all.filter((i) => !side(i));
  const n = (f) => items.filter(f).length;
  return {
    total: items.length,
    done: n((i) => i.result && i.result !== "pending"),
    pending: n((i) => i.result === "pending"),
    open: n((i) => !i.result),
    drafts: n((i) => i.draft),
  };
}

function Meter({ t }) {
  const seg = [["已定", t.done, "var(--ok)"], ["待定", t.pending, "var(--amber)"]];
  return (
    <div aria-label="会上进度" className="mw-m">
      <div className="bar mbar">
        {seg.map(([k, v, c]) => v > 0 && <i key={k} title={`${k} ${v}`} className="wv wc" style={{ "--w": (v / (t.total || 1)) * 100, "--c": c }} />)}
      </div>
      <div className="sub mt6">已定 {t.done} · 待定 {t.pending} · 未点 {t.open} / 共 {t.total}</div>
    </div>
  );
}

// 会上改（54-v4 MD.edit）：弹框对照原建议值和客户会上的说法；会上定了就“改为”，会上定不了打“会后”进回收
function EditDialog({ it, mode, onMark, onClose }) {
  const [val, setVal] = useState(it.value || "");
  const [after, setAfter] = useState(false);
  const save = async () => { if (await onMark(it, after ? "pending" : mode, after ? "" : val.trim())) onClose(); };
  return (
    <dialog open className="confirm-dlg pnl pad" aria-label={`会上改：${it.label}`}
      onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <h2 className="h2">会上改：{it.label}</h2>
      <div className="sub">原建议值</div>
      <div aria-label="原建议值" className="mt6 mb12">{it.suggested || <span className="sub">（无建议值）</span>}
        <span className="sub"> · {it.source ? `来源：${it.source}` : "待补来源"}</span></div>
      <label className="col">
        <span className="sub">客户会上的说法</span>
        <textarea className="inp" rows={3} value={val} placeholder="会上改为…" aria-label={`改为：${it.label}`} autoFocus
          onChange={(e) => setVal(e.target.value)} />
      </label>
      <div className="u-tabs mt10 mb8" role="group" aria-label="处理">
        <button type="button" className={after ? "" : "on"} onClick={() => setAfter(false)}>会上确认</button>
        <button type="button" className={after ? "on" : ""} onClick={() => setAfter(true)}>会后确认（进回收）</button>
      </div>
      <div className="row je">
        <button type="button" className="u-btn" onClick={onClose}>取消</button>
        <button type="button" className="u-btn confirm-ok" disabled={!after && !val.trim()} onClick={save}>保存</button>
      </div>
    </dialog>
  );
}

function ItemRow({ it, big, locked, onMark, choices = CHOICES }) {
  const [edit, setEdit] = useState("");
  const shown = it.value && it.result !== "confirm" ? it.value : it.suggested;
  return (
    <li data-item={it.id} className={big ? "mt-item fs3" : "mt-item"}>
      <span className="u-chip c-n">{it.category} {it.category_name}</span>
      <div>
        <b>{it.label}</b>{it.draft && <> <StatusChip tone="meeting" title="Agent 从纪要预填，点一次即核对">◆ 待核对</StatusChip></>}
        <div className="mt2">{shown || <span className="sub">（无建议值）</span>}</div>
        <div className="sub">{it.source ? `来源：${it.source}` : "待补来源"}{it.result && ` · ${it.result_name}`}</div>
        {edit && <EditDialog it={it} mode={edit} onMark={onMark} onClose={() => setEdit("")} />}
      </div>
      {!locked && (
        <span className="d-f g4">
          {choices.map(([r, label, needs]) => (
            <button key={r} type="button" className={`u-btn sm${it.result === r && !it.draft ? " on" : ""}`}
              onClick={() => (needs ? setEdit(r) : onMark(it, r))}>{label}</button>
          ))}
        </span>
      )}
    </li>
  );
}

// 议程投屏（54-v4 ag）：按类别列本场要定的事，只读、大字号，可直接投屏；不显示会上记录
function Agenda({ name, m, t }) {
  const cats = [];
  m.items.forEach((i) => {
    const c = cats.find((x) => x.k === i.category) || (cats.push({ k: i.category, name: i.category_name, items: [] }), cats.at(-1));
    c.items.push(i);
  });
  return (
    <div className="pnl pad fs3" aria-label="议程投屏">
      <b>{name} · 投屏</b>
      <ol className="mt6 lh19">
        {cats.map((c) => <li key={c.k}>{c.name}：{c.items.map((i) => i.label).join("、")}</li>)}
      </ol>
      <div className="sub">本场要定 {t.total} 项；会上定不了的打“会后”，会后书面确认。</div>
      <div className="sub mt8">投屏只读；本页内容为差距分析与整改建议，不构成测评或认证结论。</div>
    </div>
  );
}

function Host({ name }) {
  const h = HOSTS[name] || HOSTS.启动会;
  return (
    <details className="pnl pad mb12" open aria-label="主持提示">
      <summary>主持提示（新手默认展开）</summary>
      <div className="sub lh19">
        <b>开场 1 分钟</b>：{h[0]}<br /><b>逐项确认</b>：{h[1]}<br /><b>客户说“不同意”时三种接法</b>：{NO3}
      </div>
    </details>
  );
}

// 会上记录（54-v4 rec）：只在我方笔记本显示，不投屏；会开着时记，会后作纪要素材
function Notes({ name, notes, locked, onNote }) {
  const [text, setText] = useState("");
  const add = async () => { if (await onNote(text.trim())) setText(""); };
  return (
    <>
      <Host name={name} />
      <div className="pnl pad" aria-label="会上记录">
        <div className="sb"><b>会上记录</b><span className="sub">只在我方笔记本显示，不投屏</span></div>
        <ul className="lst">
          {notes.map((i) => <li key={i.id}>· {i.value}<span className="sub"> · {i.decided_by}</span></li>)}
          {!notes.length && <li className="sub">还没有会上记录</li>}
        </ul>
        {!onNote && <div className="sub mt8">本场的客户意见在“请您确认”逐条录入和处理。</div>}
        {onNote && !locked && (
          <div className="row g6 mt6">
            <textarea className="inp f1" rows={2} value={text} placeholder="客户原话要点、分歧、要会后跟进的事（勿填口令、IP、个人信息）"
              aria-label="记一条会上记录" onChange={(e) => setText(e.target.value)} />
            <button type="button" className="u-btn sm" disabled={!text.trim()} onClick={add}>记一条</button>
          </div>
        )}
      </div>
    </>
  );
}

function Live({ name, m, t, notes, locked, onMark, onNote, choices, extra, recorder, start = "ask" }) {
  const [big, setBig] = useState(false);
  const [sub, setSub] = useState(start);
  const label = { ask: `请您确认（会上 ${t.total - t.pending} · 会后 ${t.pending}）`, ag: "议程投屏", rec: `会上记录 ${notes.length}`, desk: "记录台" };
  const subs = recorder ? [...LIVE_TABS, ["desk", "记录台"]] : LIVE_TABS;
  return (
    <>
      <div className="sub mb8">各场会同一骨架：请您确认（会上 / 会后打标）｜议程投屏｜会上记录</div>
      <div className="u-tabs mb12" role="group" aria-label="会议模式">
        {subs.map(([k]) => (
          <button key={k} type="button" aria-pressed={sub === k} className={sub === k ? "on" : ""} onClick={() => setSub(k)}>{label[k]}</button>
        ))}
      </div>
      {sub === "ag" && <Agenda name={name} m={m} t={t} />}
      {sub === "desk" && recorder}
      {sub === "rec" && <Notes name={name} notes={notes} locked={locked} onNote={onNote} />}
      {sub === "ask" && (
        <>
          <div className="row g12 wrap mb8">
            <Meter t={t} />
            <span className="sub">会上点过确认的只进纪要；打“会后”（待定）的自动进本会回收基线。</span>
            <span className="f1" />
            <button type="button" className="u-btn sm" onClick={() => setBig(!big)}>{big ? "字号 A−" : "字号 A+"}</button>
          </div>
          {!locked && extra}
          <ul className="lst" aria-label="请您确认">
            {m.items.map((it) => <ItemRow key={`${it.id}-${it.result}-${it.draft}`} it={it} big={big} locked={locked} onMark={onMark} choices={choices(it)} />)}
            {/* issue 2150 C：方案评审会开会时还没有评审意见，空列表不渲染成看不见的空框 */}
            {!m.items.length && <li className="sub">还没有要客户确认的事项{!locked && extra ? "：会上用上方“记一条”录入评审意见；客户没有意见也录一条“无意见”并选接受" : ""}</li>}
          </ul>
          <div className="sub mt8">本页内容为差距分析咨询的工作安排，不构成测评或认证结论。</div>
        </>
      )}
    </>
  );
}

// issue 2034（60-v10 会议页页头）：导入（同一个导入抽屉）、导出离线记录（两种形态）；已确认的会“重开”= 去纪要追加更正
function MeetingActs({ code, onOffline, onReopen }) {
  return (
    <div className="row g8 wrap mb8" aria-label="会议页操作">
      <ImportButton code={code} />
      <button type="button" className="u-btn sm" onClick={onOffline}>导出离线记录</button>
      {onReopen && <button type="button" className="u-btn sm" title="已确认的会原确认项只读，重开后在纪要里追加更正" onClick={onReopen}>重开</button>}
    </div>
  );
}

// issue 2034（60-v10 会后 · 纪要）：客户版 = 纪要页签（会上定的事与会后确认事项），内部版 = 会上记录（含速记）
function MinutesCard({ m, onClient, onInternal }) {
  const pending = m.items.filter((i) => i.result === "pending").length;
  return (
    <div className="pnl pad mb12" aria-label="纪要">
      <div className="sb"><h3 className="h3">纪要</h3><span className="sub">会上定的自动成骨架，Agent 起草两版</span></div>
      <div className="row g8 mt6">
        <button type="button" className="u-btn sm" onClick={onClient}>客户版</button>
        <button type="button" className="u-btn sm" onClick={onInternal}>内部版</button>
      </div>
      <div className="sub mt8">离线确认表（只装会上没定的）：{pending ? `${pending} 项 · 会议确认后在“回收”页签导出` : "没有待定项"}</div>
    </div>
  );
}

// 会后回流基线（54-v4 BASE）：本会打“会后”的项；离线确认表导回并应用后（追加更正）算已回流，到期未回标逾期
export function baseline(items = []) {
  const fixed = new Set(items.filter((i) => i.category === FIX).map((i) => i.source));
  const rows = items.filter((i) => !side(i) && i.result === "pending")
    .map((i) => ({ ...i, state: fixed.has(String(i.id)) ? "ok" : i.overdue ? "late" : "wait" }));
  const n = (s) => rows.filter((r) => r.state === s).length;
  return { rows, ok: n("ok"), late: n("late"), wait: n("wait") };
}
const BASE_STATE = { ok: ["已回流", "ok"], late: ["逾期 · 已冒泡", "danger"], wait: ["未回流", "muted"] };
// issue 1335 / 1342（54-v4 m1-post）：固定回流材料由产品配置给出（接口 m.returns：材料、谁提供、截止、状态、去处理入口），
// 会议确认后起算截止；顾问点“已回流”登记（可撤销），逾期的进项目经理“我的任务”并在驾驶舱“客户”灯标红
function Baseline({ code, m, items, onTab, onReturned }) {
  const b = baseline(items);
  const fixed = m.returns || [];
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const toggle = async (r) => {
    setBusy(r.key);
    setErr("");
    try { await api.meetingReturn(code, m.id, r.key, r.state !== "ok"); await onReturned?.(); }
    catch (e) { setErr(e.message || "登记失败"); } finally { setBusy(""); }
  };
  if (!b.rows.length && !fixed.length) return null;
  const seg = [["已回流", b.ok, "var(--ok)"], ["逾期", b.late, "var(--crim)"], ["未回流", b.wait, "var(--ln2)"]];
  const go = (to, label) => to.startsWith("tab:")
    ? <button type="button" className="u-btn sm" onClick={() => onTab(to.slice(4))}>{label}</button>
    : <RelLink to={`/project/${encodeURIComponent(code)}/${to}`}>{label}</RelLink>;
  return (
    <div className="pnl pad mb12" aria-label="会后回流">
      <div className="sb"><b>回流基线清单</b><span className="sub">回流基线 {b.rows.length} 项 · 已回流 {b.ok} · 逾期 {b.late} · 未回流 {b.wait}{fixed.length > 0 && ` · 固定回流材料 ${fixed.length} 项（已回流 ${fixed.filter((r) => r.state === "ok").length}）`}</span></div>
      {b.rows.length > 0 && (
        <div className="bar mbar mt8 mb8">
          {seg.map(([k, v, c]) => v > 0 && <i key={k} title={`${k} ${v}`} className="wv wc" style={{ "--w": (v / b.rows.length) * 100, "--c": c }} />)}
        </div>
      )}
      <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>材料</th><th>谁提供</th><th>截止</th><th>状态</th><th>去处理</th></tr></thead>
          <tbody>
            {fixed.map((r) => (
              <tr key={r.key}>
                <td>{r.name}</td><td>{r.who}</td><td>{r.due || "—"}</td>
                <td><StatusChip tone={BASE_STATE[r.state][1]}>{BASE_STATE[r.state][0]}</StatusChip>{r.returned_by && <span className="sub"> · {r.returned_by}</span>}</td>
                <td className="row g8">
                  {r.to && go(r.to, r.label || "去处理")}
                  <button type="button" className="u-btn sm" disabled={busy === r.key} onClick={() => toggle(r)}>{r.state === "ok" ? "撤销回流" : "已回流"}</button>
                </td>
              </tr>
            ))}
            {b.rows.map((r) => (
              <tr key={r.id}>
                <td>{r.label}<span className="sub">（会后确认）</span></td><td>客户接口人</td><td>{r.due || "—"}</td>
                <td><StatusChip tone={BASE_STATE[r.state][1]}>{BASE_STATE[r.state][0]}</StatusChip></td>
                <td><span className="sub">下方离线确认表</span></td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {err && <div className="note-amber" role="alert">{err}</div>}
      <div className="sub mt8">基线由本会打“会后”的项 + 固定回流材料（产品配置，会议确认后起算截止）自动生成；会后离线确认表签回导入并应用后算已回流，逾期的进责任人“我的任务”并在驾驶舱标红。</div>
    </div>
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
      <h4 className="h4-sec">三、追加更正（{fixes.length}）</h4>
      <ul className="lst" aria-label="更正记录">
        {fixes.map((i) => <li key={i.id}><b>{i.label}</b>：{i.value}<span className="sub"> · {i.decided_by}</span></li>)}
        {!fixes.length && <li className="sub">没有更正</li>}
      </ul>
      <div aria-label="追加更正" className="d-f g6 ai-s wrap mt6">
        <select className="inp" value={target} aria-label="更正哪一项" onChange={(e) => setTarget(e.target.value)}>
          <option value="">纪要整体</option>
          {m.items.map((i) => <option key={i.id} value={i.id}>{i.label}</option>)}
        </select>
        <textarea className="inp w-l" rows={2} value={text} placeholder="会已开完，确认项只读；有出入在这里追加更正"
          aria-label="更正内容" onChange={(e) => setText(e.target.value)} />
        <button type="button" className="u-btn sm" disabled={!text.trim()} onClick={add}>追加更正</button>
      </div>
    </>
  );
}

function Minutes({ code, m, t, locked, setErr, fixes, onCorrect, generic }) {
  const [job, setJob] = useState(null);
  const refresh = useCallback(() => (generic ? api.meetingMinutesState(code, m.id).then(setJob).catch(() => {}) : Promise.resolve()), [code, m.id, generic]);   // 可忽略：只是纪要回填进度的轮询，取不到下次刷新或手动导入时会再取
  useEffect(() => { refresh(); }, [refresh]);
  const upload = async (f) => {
    if (!f) return;
    setErr("");
    try { await api.meetingMinutes(code, m.id, f); await refresh(); } catch (e) { setErr(e.message || "导入失败"); }
  };
  const done = m.items.filter((i) => i.result && i.result !== "pending");
  const after = m.items.filter((i) => i.result === "pending");
  return (
    <>
      <div className="row g8 wrap mb8">
        <span className="sub">会上已定的自动成纪要骨架；有手记或客户纪要可导入，Agent 预填的项标 ◆ 待核对。</span>
        <span className="f1" />
        {!locked && generic && (
          <label className="u-btn sm">导入会议纪要
            <input type="file" hidden accept=".docx,.txt,.md,.pdf" aria-label="导入会议纪要" onChange={(e) => upload(e.target.files?.[0])} />
          </label>
        )}
      </div>
      {job?.status && <div className={job.status === "failed" ? "note-amber" : "sub"}>纪要预填：{JOB[job.status] || job.status}{job.error && ` · ${job.error}`}</div>}
      {t.drafts > 0 && <div className="note-amber mt6 mb8">◆ 待核对 {t.drafts} 项：回“会议模式”逐项点一次即核对。</div>}
      <h4 className="h4-sec">一、会上已确认（{done.length}）</h4>
      <ul className="lst" aria-label="纪要骨架">
        {done.map((i) => <li key={i.id}><b>{i.label}</b>：{i.result === "confirm" || !i.value ? i.suggested : i.value}{i.result !== "confirm" && <span className="sub">（{i.result_name || "会上改"}）</span>}</li>)}
        {!done.length && <li><EmptyState title="会上还没有确认项">回“会议模式”逐项点“确认”或“改为…”。</EmptyState></li>}
      </ul>
      <h4 className="h4-sec">二、会后确认事项（{after.length}）</h4>
      <ul className="lst" aria-label="会后确认事项">
        {after.map((i) => <li key={i.id}><b>{i.label}</b><span className="sub"> · 会后由客户书面确认，进回收</span></li>)}
        {!after.length && <li className="sub">没有待定项</li>}
      </ul>
      {locked && generic && <Corrections m={m} fixes={fixes} onCorrect={onCorrect} />}
    </>
  );
}

function Back({ code, m, all, t, pv, locked, onConfirm, canConfirm, generic, strict, onChanged, onTab, onReload }) {
  const blocked = !pv || pv.unmarked > 0 || pv.drafts > 0;
  const groups = {};
  (pv?.effects || []).forEach((e) => { const k = EFFECT[e.kind] || "下游刷新"; (groups[k] ||= []).push(e); });
  return (
    <>
      <div className="row g12 wrap mb8">
        <Meter t={t} />
        <span className="f1" />
        {locked
          ? <StatusChip tone="ok">已确认{m.confirmed_by && ` · ${m.confirmed_by}`}</StatusChip>
          : canConfirm
            ? <button type="button" className="u-btn pri" disabled={blocked} onClick={onConfirm}>确认并刷新下游</button>
            : <StatusChip tone="info">{blocked ? "只有项目经理能确认" : "已点完，等项目经理确认"}</StatusChip>}
      </div>
      <Baseline code={code} m={m} items={all} onTab={onTab} onReturned={onReload} />
      {!locked && pv && (pv.unmarked > 0 || pv.drafts > 0) && (
        <div className="note-amber">还有 {pv.unmarked} 项未点{pv.drafts > 0 && `、${pv.drafts} 项 ◆ 待核对`}，处理完才能确认。</div>
      )}
      <div className="sub mt8 mb8">{locked ? "已刷新的下游（只有项目经理能确认）：" : "确认后将刷新（预览，不落库；只有项目经理能确认）："}</div>
      {Object.entries(groups).map(([k, list]) => (
        <div key={k} className="mt6">
          <StatusChip tone={k === "下游刷新" ? "info" : "warn"}>{k} {list.length}</StatusChip>
          <ul className="lst">{list.map((e, n) => <li key={n}>{e.text}</li>)}</ul>
        </div>
      ))}
      {strict && (
        <div className="mt6" aria-label="严格保护摘要卡导入">
          <div className="sub">严格保护：会上资料不出客户现场，摘要卡在这里导入（与 现场访谈 › 准备 第 2 层同一入口）。</div>
          <StrictCards code={code} onChange={onChanged} />
        </div>
      )}
      {pv && !pv.effects.length && <EmptyState title="没有需要刷新的下游">本次确认只改纪要本身，可以直接确认。</EmptyState>}
      {locked && generic && t.pending > 0 && <OfflineConfirm code={code} mid={m.id} />}{/* 六期 A130：会后离线确认表 */}
    </>
  );
}

function Opinions({ m, pv }) {
  const rows = m.items.filter((i) => i.result && i.result !== "confirm" && i.result !== "accept" || i.category === "R");
  const fx = (i) => (pv?.effects || []).filter((e) => e.item === i.key || e.item === i.id || (e.items || []).includes(i.key));
  if (!rows.length) return <EmptyState title="客户没有提出修改或待定意见">逐项都已认可，回“回收”页签确认即可。</EmptyState>;
  return (
    <div className="tbl-wrap">
    <table aria-label="意见去向" className="w100 bc">
      <thead><tr><th align="left">意见</th><th align="left">内容</th><th align="left">去向</th></tr></thead>
      <tbody>
        {rows.map((i) => (
          <tr key={i.id} className="bt-ln">
            <td>{i.label}</td>
            <td>{i.category === "R" ? i.suggested : i.value || <span className="sub">{i.result_name || "待定"}</span>}</td>
            <td>{fx(i).map((e, n) => <div key={n}><StatusChip tone={e.kind === "change_order" ? "warn" : "info"}>{EFFECT[e.kind] || "下游"}</StatusChip> <span className="sub">{e.text}</span></div>)}
              {!fx(i).length && <span className="sub">{i.result ? "只进纪要" : "未处理"}</span>}</td>
          </tr>
        ))}
      </tbody>
    </table>
    </div>
  );
}

const EFFECT = { event: "下游刷新", stale: "交付件需更新", change_order: "变更单候选", reword: "改措辞回写", evidence: "补证",
  customization: "项目定制项", rework: "Agent 回改待审", roadmap: "路线图重排",
  acceptance: "验收对照回写" };   // #1175：结项汇报会逐条确认验收，确认后回写收尾 › 验收对照

// 通用会议（A103）：按 kind 取本项目同类最近一场会
const generic = (kind) => ({
  generic: true,
  load: async (code) => {
    const { items } = await api.meetings(code);
    const same = items.filter((x) => x.kind === kind).sort((a, b) => b.id - a.id);
    if (!same.length) return null;
    // A228：同类会第 2 次起标“第 N 次”，带上一次的 id 出修订对照
    return { ...(await api.meeting(code, same[0].id)), round: same.length, prev_id: same[1]?.id || null };
  },
  open: async (code) => { const r = await api.openMeeting(code, kind); return r.items ? r : api.meeting(code, r.id); },
  mark: (code, m, it, result, value) => api.markMeetingItem(code, m.id, it.id, result, value),
  preview: (code, m) => api.meetingPreview(code, m.id),
  confirm: (code, m) => api.confirmMeeting(code, m.id),
  canConfirm: (m) => can(m, "confirm"),
});

// ⑬ 中期汇报回流：K 每条不符合 / 部分符合的发现，L 新增章节、M 口径（没有 / 写内容）
export const MIDTERM = {
  choices: (it) => (it.category === "K"
    ? [["accept", "接受", false], ["evidence", "补证", false], ["reword", "改措辞", true]]
    : [["none", "没有", false], ["change", "写内容", true]]),
  load: (code) => api.midtermReturn(code).then((r) => r.meeting),
  open: (code) => api.openMidtermReturn(code),
  mark: (code, m, it, result, value) => api.markMidterm(code, it.id, result, value),
  preview: (code) => api.midtermPreview(code),
  confirm: (code) => api.confirmMidterm(code),
  canConfirm: () => true,       // 后端只认本项目项目经理，别人点了提示原因
};

// ⑰ 方案评审回流：评审意见（R）逐条录入，处理三选一
const reviewItems = (m) => m && { ...m, items: m.items.map((i) => ({ ...i, key: i.target, label: i.target_name, suggested: i.text })) };
let reviewCan = false;
let reviewTargets = [];       // #1197：“涉及”下拉选项（后端给中文名，value 是内部键，界面不显示）
export const REVIEW = {
  choices: () => [["accept", "接受", false], ["change_order", "转变更单", true], ["rework", "Agent 回改", false]],
  load: (code) => api.reviewReturn(code).then((r) => {
    reviewCan = !!r.can_confirm; reviewTargets = r.targets || [];
    return reviewItems(r.meeting);
  }),
  open: (code) => api.openReviewReturn(code).then(reviewItems),
  mark: (code, m, it, result, value) => api.markReview(code, it.id, result, value).then((r) => reviewItems({ items: [r] }).items[0]),
  preview: (code) => api.reviewPreview(code),
  confirm: (code) => api.confirmReview(code),
  canConfirm: () => reviewCan,
  targets: () => reviewTargets,
};

function AddOpinion({ onAdd, targets = [] }) {
  const groups = [...new Set(targets.map((t) => t.group))];
  const [text, setText] = useState("");
  const [target, setTarget] = useState("");
  const add = async () => { if (await onAdd(text.trim(), target.trim())) { setText(""); setTarget(""); } };
  return (
    <div aria-label="录入评审意见" className="d-f g6 ai-s wrap mb8">
      <select className="inp" value={target} title="涉及：方案、制度包、路线图的整件或某一章，或路线图措施" aria-label="涉及" onChange={(e) => setTarget(e.target.value)}>
        <option value="">{targets.length ? "选涉及的交付件或章" : "还没有可选的交付件或章"}</option>
        {groups.map((g) => (
          <optgroup key={g} label={g}>
            {targets.filter((t) => t.group === g).map((t) => <option key={t.value} value={t.value}>{t.name}</option>)}
          </optgroup>
        ))}
      </select>
      <textarea className="inp w-l" rows={2} value={text} placeholder="会上或批注里的评审意见" aria-label="评审意见" onChange={(e) => setText(e.target.value)} />
      <button type="button" className="u-btn sm" disabled={!text.trim() || !target.trim()} onClick={add}>记一条</button>
    </div>
  );
}

export default function MeetingTabs({ code, kind, title, onChanged, src: given, strict = false, light = false }) {
  const [src] = useState(() => given || generic(kind));
  const [m, setM] = useState(undefined);       // undefined 加载中，null 还没开会
  // A188（N-01）：页签进地址 ?tab=（切页签 push，同 useTab），任务卡“会后回流逾期”直达 ?tab=back
  const [params, setParams] = useSearchParams();
  const asked = TABS.some(([k]) => k === params.get("tab")) ? params.get("tab") : "";
  // A228：通用会议一页三段（会前 / 会上 / 会后），按会议时间自动切段，?stage= 可回看；月度例会轻量只有议题与回流
  const [date, setDate] = useState(null);
  const [prev, setPrev] = useState(null);
  const stages = stagesOf(light);
  const autoStage = m === undefined ? "" : phaseOf({ m, date, light });
  const pickedStage = stages.some(([k]) => k === params.get("stage")) ? params.get("stage") : "";
  const stage = pickedStage || (asked && m ? (asked === "live" ? "live" : "post") : autoStage);
  const tab = asked || "live";
  const setTab = (k) => setParams((cur) => { const n = new URLSearchParams(cur); n.set("tab", k); return n; });
  const setStage = (k) => setParams((cur) => { const n = new URLSearchParams(cur); n.set("stage", k); n.delete("tab"); return n; });
  const [pv, setPv] = useState(null);
  const [err, setErr] = useState("");
  const [off, setOff] = useState(false);       // issue 2034：离线录入两种形态
  const [liveSub, setLiveSub] = useState("");
  const load = useCallback(async () => {
    try { setM((await src.load(code)) || null); } catch (e) { setErr(e.message || "加载失败"); }
  }, [code, src]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!src.generic || !api.clientMeetings) return;
    api.clientMeetings(code).then((r) => setDate(planDate(r?.items || r || [], title || ""))).catch(() => {});   // 可忽略：取不到会期按会议状态切段
  }, [code, title, src]);
  useEffect(() => {
    if (!m?.prev_id) return;
    api.meeting(code, m.prev_id).then(setPrev).catch(() => {});   // 可忽略：取不到上一次只是不出修订对照
  }, [code, m?.prev_id]);  useEffect(() => {
    if (!m || (tab !== "back" && tab !== "op")) return;
    src.load(code).then((r) => r && setM({ ...r })).catch(() => {});   // 可忽略：切页签时顺带刷新，已有数据仍在；真正的失败由下一行预览报错
    src.preview(code, m).then(setPv).catch((e) => setErr(e.message || "预览失败"));
  }, [tab, code, m?.id]);   // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    setErr("");
    try { setM(await src.open(code)); }
    catch (e) { setErr(e.message || "开会失败"); }
  };
  const onMark = async (it, result, value = "") => {
    setErr("");
    try {
      const r = await src.mark(code, m, it, result, value);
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
  const onNote = async (text, tag = "") => {
    setErr("");
    try {
      const r = await api.meetingNote(code, m.id, text, tag);
      setM((cur) => ({ ...cur, items: [...cur.items, r] }));
      return true;
    } catch (e) { setErr(e.message || "记录失败"); return false; }
  };
  const onTag = async (it, body) => {
    setErr("");
    try {
      const r = await api.meetingItemTag(code, m.id, it.id, body);
      setM((cur) => ({ ...cur, items: cur.items.map((x) => (x.id === it.id ? { ...x, ...body, ...(r?.id ? r : {}) } : x)) }));
      return true;
    } catch (e) {
      setErr(e.message || "保存失败");
      return false;
    }
  };
  const onAdd = async (text, target) => {
    setErr("");
    try {
      const r = await api.addReviewOpinion(code, text, target);
      setM((cur) => ({ ...cur, items: [...cur.items, reviewItems({ items: [r] }).items[0]] }));
      return true;
    } catch (e) { setErr(e.message || "录入失败"); return false; }
  };
  const onConfirm = async () => {
    setErr("");
    try { await src.confirm(code, m); setM({ ...(await src.load(code)) }); onChanged?.(); }
    catch (e) { setErr(e.message || "确认失败"); }
  };

  const name = title || m?.kind_name || "会议";
  if (m === undefined) return err ? <LoadFail what={name} onRetry={() => { setErr(""); load(); }} /> : <Loading inline />;
  const bar = src.generic && <StageBar stages={stages} cur={stage} now={autoStage} onPick={setStage} />;
  const offline = off && <OfflineDialog code={code} m={src.generic ? m : null} onClose={() => setOff(false)} />;
  // issue 2034：中期汇报会、方案评审会还没开会时同样先出会前（议程、参会与分工），不再只给一个“开始会议”
  if (m === null || (src.generic && stage === "pre")) {
    return (
      <section aria-label={`${name} · 会议`}>
        <div className="row mb8"><b>{name}</b>{m?.round > 1 && <StatusChip tone="info">第 {m.round} 次</StatusChip>}</div>
        <MeetingActs code={code} onOffline={() => setOff(true)} />
        {offline}
        {src.generic && strict && <StrictBar />}
        {bar}
        {err && <div className="note-amber mb8">{err}</div>}
        <MeetingPrep code={code} title={name} m={m} light={light} date={date} onStart={start} onOffline={() => setOff(true)} />
      </section>
    );
  }
  const t = tally(m.items);
  const locked = m.status !== "open";
  const fixes = m.items.filter((i) => i.category === FIX);
  const notes = m.items.filter((i) => i.category === NOTE);
  const base = { ...m, items: m.items.filter((i) => !side(i)) };
  const count = { live: `${t.done + t.pending}/${t.total}`, min: t.done, back: t.pending, op: base.items.filter((i) => i.result && i.result !== "confirm" && i.result !== "accept").length };
  const choices = src.choices || (() => CHOICES);
  return (
    <section aria-label={`${name} · 会议`}>
      <div className="row mb8">
        <b>{name}</b>
        <StatusChip tone={locked ? "ok" : "meeting"}>{locked ? "已确认" : "回流中"}</StatusChip>
        {m.round > 1 && <StatusChip tone="info">第 {m.round} 次</StatusChip>}
      </div>
      <MeetingActs code={code} onOffline={() => setOff(true)}
        onReopen={src.generic && locked ? () => { setErr(""); setTab("min"); } : null} />
      {offline}
      {src.generic && strict && <StrictBar />}
      {bar}
      <MeetingRing kind={src === MIDTERM ? "mid" : src.generic ? kind : ""} items={base.items} />{/* issue 2008：确认事项环 / 异议处理环（60-v10） */}
      {src.generic && stage === "post" && <ReflowPreview code={code} m={m} onDone={onChanged} />}
      {src.generic && stage === "post" && !light && (
        <MinutesCard m={base} onClient={() => setTab("min")} onInternal={() => { setLiveSub("rec"); setTab("live"); }} />
      )}
      {src.generic && stage === "post" && m.round > 1 && prev && <Revision round={m.round} rows={revision(prev.items || [], m.items)} />}
      <div className="u-tabs mb12" role="tablist">
        {TABS.map(([k, label]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : ""} onClick={() => setTab(k)}>
            {label} <span className="sub">{count[k]}</span>
          </button>
        ))}
      </div>
      {err && <div className="note-amber mb8">{err}</div>}
      {tab === "live" && <Live key={liveSub || "ask"} start={liveSub || "ask"} name={name} m={base} t={t} notes={notes} locked={locked} onMark={onMark} onNote={src.generic ? onNote : null} choices={choices}
        recorder={src.generic && <MeetingRecorder m={base} notes={notes} locked={locked} onMark={(it, d, v) => onMark(it, d, v)} onNote={onNote} onTag={onTag} onExport={() => setOff(true)} />}
        extra={src === REVIEW && <AddOpinion onAdd={onAdd} targets={src.targets()} />} />}
      {tab === "min" && <Minutes code={code} m={base} t={t} locked={locked} setErr={setErr} fixes={fixes} onCorrect={onCorrect} generic={!!src.generic} />}
      {tab === "back" && <Back code={code} m={base} all={m.items} t={t} pv={pv} locked={locked} onConfirm={onConfirm} canConfirm={src.canConfirm(m)} generic={!!src.generic} strict={strict} onChanged={onChanged} onTab={setTab} onReload={load} />}
      {tab === "op" && <Opinions m={base} pv={pv} />}
    </section>
  );
}
