// 六期 A228（issue 1527）：会议页一页三段——会前 / 会上 · 记录台（MeetingRecorder）/ 会后 · 回流预览（ReflowPreview），
// 二次汇报“第 2 次”与修订对照，严格保护页头提示条。依据：总成 v3.2 5.6、工序 v2 4.4 与八节、v7 p59-*-mtg、p59-monthly。
// 只放人要做的事：去向由程序规则给出、Agent 只给建议，每条可改，一次提交、一个事务（A222 接口）。
// 平台不发邮件：通知文本只复制。记录台只在我方笔记本显示，不投屏。
// issue 1688（v10 第 3339、3340 行）：会前分工（主讲 / 记录台 / 计时与异议登记，选本项目成员）与月度例会议题
// （按台账拼草稿，勾选确认、上下排序后保存）落库；接口读不到时按模板只读显示。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { EmptyState, StatusChip } from "./kit.jsx";
import { LoadFail, ProjectLoading } from "./common.jsx";
import { countDest, DEST, DISP, dispOf, noticeText, TAGS, tagsOf } from "../meetingStages.js";

const PRE = {
  启动会: ["启动会 PPT", "待确认事项（客户版）", "范围与计划确认单"],
  中期汇报会: ["差距报告（汇报版）", "事实确认表", "汇报 PPT"],
  方案评审会: ["取舍决策卡", "目标方案", "评审 PPT"],
  结项汇报会: ["结项 PPT", "交付件清单", "验收单"],
};
const AGENDA = {
  启动会: ["开场与介绍", "项目背景与范围", "交付件与验收", "日程与资料", "干系人、约束与口径", "下一步"],
  中期汇报会: ["开场与回顾", "事实确认表回收情况", "差距分析主要发现", "符合性初判汇总", "下一步与方案会安排"],
  方案评审会: ["取舍决策", "目标方案", "整改建议路线图", "制度包"],
  结项汇报会: ["交付回顾", "交付件逐项确认", "验收与后续"],
  月度例会: ["本月进展", "逾期任务", "回收逾期", "风险"],
};
const DTONE = { 确认: "ok", 改为: "info", 待定: "warn", 记为变更: "danger" };

export function agendaOf(title, m) {
  if (!m?.items?.length) return AGENDA[title] || AGENDA.启动会;
  const cats = [];
  m.items.forEach((i) => {
    const c = cats.find((x) => x.k === i.category) || (cats.push({ k: i.category, name: i.category_name, n: 0 }), cats.at(-1));
    c.n += 1;
  });
  return cats.map((c) => `${c.name}（待确认 ${c.n} 项）`);
}

export function StageBar({ stages, cur, now, onPick }) {
  return (
    <div className="u-tabs mb12 mseg" role="group" aria-label="会议三段">
      {stages.map(([k, label]) => (
        <button key={k} type="button" aria-pressed={cur === k} className={cur === k ? "on" : ""} onClick={() => onPick(k)}>
          {label}{now === k && <span className="sub"> · 当前</span>}
        </button>
      ))}
    </div>
  );
}

export function StrictBar() {
  return (
    <div className="note-amber mb8" role="note" aria-label="严格保护提示">
      严格保护项目：资料不出客户现场；会上条目只记占位符，回流只带去标识条目，摘要卡经客户书面同意后导入。
    </div>
  );
}

export const PREP_KIND = { 启动会: "kickoff", 中期汇报会: "midterm", 方案评审会: "review", 结项汇报会: "closing", 月度例会: "monthly" };
const ROLE_KEYS = [["lead", "主讲"], ["scribe", "记录台"], ["timer", "计时与异议登记"]];

export function moveItem(rows, i, d) {
  const j = i + d;
  if (j < 0 || j >= rows.length) return rows;
  const out = [...rows];
  [out[i], out[j]] = [out[j], out[i]];
  return out;
}

// 分工：三项各选一位本项目成员，保存后写进会前清单；issue 2034（60-v10 参会与分工）：表头“我方 | 分工”，读不到时按三项分工只读显示
function RolesTable({ prep, roles, onPick }) {
  const name = (u) => prep?.members?.find((x) => x.username === u)?.name || u || "（未定）";
  return (
    <div className="tbl-wrap">
      <table className="tbl mt6" aria-label="我方分工">
        <thead><tr><th>我方</th><th>分工</th></tr></thead>
        <tbody>{ROLE_KEYS.map(([k, n]) => (
          <tr key={k}>
            <td>{onPick ? (
              <select className="inp" value={roles[k] || ""} aria-label={`分工：${n}`} onChange={(e) => onPick(k, e.target.value)}>
                <option value="">（未定）</option>
                {prep.members.map((x) => <option key={x.username} value={x.username}>{x.name}</option>)}
              </select>
            ) : <span className="sub">{name(roles?.[k])}</span>}</td>
            <td>{n}</td>
          </tr>))}</tbody>
      </table>
    </div>
  );
}

function RolesPanel({ code, kind, prep, onSaved }) {
  const [roles, setRoles] = useState(prep.roles);
  const [msg, setMsg] = useState("");
  const save = async () => {
    setMsg("");
    try { onSaved(await api.saveMeetingRoles(code, kind, roles)); setMsg("分工已定，写入会前清单"); }
    catch (e) { setMsg(e.message || "保存失败"); }
  };
  return (
    <div aria-label="分工">
      <RolesTable prep={prep} roles={roles} onPick={(k, v) => setRoles({ ...roles, [k]: v })} />
      <div className="row g8 mt6">
        <button type="button" className="u-btn sm pri" onClick={save}>确定分工</button>
        {msg && <span className="sub" role="status">{msg}</span>}
      </div>
    </div>
  );
}

// 月度例会议题：草稿从台账与风险拼；勾选确认、上下排序，保存后以保存的为准
function AgendaEditor({ code, kind, prep, onSaved }) {
  const [rows, setRows] = useState(() => prep.agenda.map((a, i) => ({ ...a, id: i, on: true })));
  const [msg, setMsg] = useState("");
  const flip = (id) => setRows((cur) => cur.map((r) => (r.id === id ? { ...r, on: !r.on } : r)));
  const save = async () => {
    setMsg("");
    try {
      onSaved(await api.saveMeetingAgenda(code, kind, rows.filter((r) => r.on).map(({ text, source }) => ({ text, source }))));
      setMsg("议题已确认并保存");
    } catch (e) { setMsg(e.message || "保存失败"); }
  };
  return (
    <div aria-label="议题确认">
      <div className="sub mt6">{prep.agenda_saved ? `已确认 · ${prep.by}` : "草稿：按台账与风险拼出，勾选要上会的、排好顺序后保存"}</div>
      <div className="tbl-wrap">
        <table className="tbl mt6">
          <thead><tr><th>序</th><th>议题</th><th>来源</th><th>排序</th></tr></thead>
          <tbody>{rows.map((r, i) => (
            <tr key={r.id}>
              <td><label className="row g6"><input type="checkbox" checked={r.on} aria-label={`上会：${r.text}`} onChange={() => flip(r.id)} />{i + 1}</label></td>
              <td>{r.text}</td><td><span className="u-chip c-n">{r.source}</span></td>
              <td><span className="row g6">
                <button type="button" className="u-btn sm" aria-label={`上移：${r.text}`} disabled={!i} onClick={() => setRows((cur) => moveItem(cur, i, -1))}>↑</button>
                <button type="button" className="u-btn sm" aria-label={`下移：${r.text}`} disabled={i === rows.length - 1} onClick={() => setRows((cur) => moveItem(cur, i, 1))}>↓</button>
              </span></td>
            </tr>))}</tbody>
        </table>
      </div>
      <div className="row g8 mt6">
        <button type="button" className="u-btn sm pri" disabled={!rows.some((r) => r.on)} onClick={save}>确认议题</button>
        {msg && <span className="sub" role="status">{msg}</span>}
      </div>
    </div>
  );
}

// 会前：议程（由模板 / 本场待确认事项生成）、参会与分工、预读件勾选、复制通知文本、预判问答只读
// issue 2034（60-v10 会前）：议程结构图——每个议题一段，段宽按本场待确认事项数（还没开会按模板等分），只示结构不写示意数字
export function AgendaChart({ agenda }) {
  const W = 560, H = 44, gap = 3;
  const w = agenda.map((a) => Math.max(1, Number((/待确认 (\d+) 项/.exec(a) || [])[1]) || 1));
  const sum = w.reduce((s, x) => s + x, 0);
  let x = 0;
  return (
    <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`议程结构 · ${agenda.length} 个议题`} className="mt6">
      {agenda.map((a, i) => {
        const len = (w[i] / sum) * (W - gap * (agenda.length - 1));
        const el = (
          <g key={`${i}-${a}`}>
            <rect x={x} y="4" width={len} height="22" rx="3" fill={i % 2 ? "var(--cyan)" : "var(--ok)"} opacity="0.75"><title>{a}</title></rect>
            <text x={x + len / 2} y="40" textAnchor="middle" fontSize="11" fill="var(--tx2)">{i + 1}</text>
          </g>
        );
        x += len + gap;
        return el;
      })}
    </svg>
  );
}

// issue 2034（60-v10 p59Offline）：离线录入两种形态——会上打印记录表（导出接口待后端）、会后离线确认表（已确认的会里仍待定的项）
export function OfflineDialog({ code, m, onClose }) {
  const [msg, setMsg] = useState("");
  const pending = (m?.items || []).filter((i) => i.result === "pending").length;
  const canConfirm = !!m && m.status !== "open" && pending > 0;
  const run = async () => {
    setMsg("");
    try { await api.meetingOfflineExcel(code, m.id); setMsg("已导出离线确认表（xlsx，带隐藏编号）"); }
    catch (e) { setMsg(e.message || "导出失败"); }
  };
  return (
    <dialog open className="confirm-dlg pnl pad" aria-label="离线录入" onCancel={(e) => { e.preventDefault(); onClose(); }}>
      <h2 className="h2">离线录入 · 两种形态</h2>
      <div className="tbl-wrap">
        <table className="tbl">
          <thead><tr><th>形态</th><th>怎么用</th><th>怎么回来</th></tr></thead>
          <tbody>
            <tr><td>打印记录表</td><td>xlsx 带隐藏编号，现场不能联网时打印手写</td><td>页头“导入”统一导入，按编号对位</td></tr>
            <tr><td>会后离线确认表</td><td>只装会上没定的（待定）项，客户书面确认后签回</td><td>“回收”页签导入后逐项应用</td></tr>
          </tbody>
        </table>
      </div>
      <div className="sub mt8">打印记录表导出接口待上线，现场先用记录台在线记；全部会议通用。</div>
      {msg && <div className="sub mt6" role="status">{msg}</div>}
      <div className="row je mt8">
        <button type="button" className="u-btn" onClick={onClose}>关闭</button>
        <button type="button" className="u-btn" disabled title="打印记录表导出接口待上线">导出记录表</button>
        <button type="button" className="u-btn pri" disabled={!canConfirm} title={canConfirm ? "" : "会议确认后、仍有待定项时才有离线确认表"} onClick={run}>导出离线确认表</button>
      </div>
    </dialog>
  );
}

// 会议 PPT：中期汇报会、方案评审会有导出接口；启动会、结项汇报会的 PPT 在对应材料页导出
const PPT = { 中期汇报会: (code) => api.midtermPpt(code), 方案评审会: (code) => api.exportPlanReview(code) };

export function MeetingPrep({ code, title, m, light, date, onStart, onOffline, children }) {
  const kind = PREP_KIND[title];
  const [prep, setPrep] = useState(null);
  const loadPrep = useCallback(() => {
    if (!kind) return undefined;
    let live = true;
    Promise.resolve().then(() => api.meetingPrep(code, kind))   // 接口读不到时按模板只读显示
      .then((r) => { if (live && r) setPrep(r); }).catch(() => {}); // 可忽略：读不到时按模板只读显示
    return () => { live = false; };
  }, [code, kind]);
  useEffect(loadPrep, [loadPrep]);
  const agenda = light && prep?.agenda?.length ? prep.agenda.map((a) => a.text) : agendaOf(title, m);
  const pre = PRE[title] || [];
  const [picked, setPicked] = useState(() => new Set(pre));
  const [msg, setMsg] = useState("");
  const text = noticeText({ code, title, when: date, agenda: agenda.map((a) => a.replace(/（.*$/, "")), pre: pre.filter((p) => picked.has(p)) });
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); setMsg("通知文本已复制；平台不发邮件，请自行发送"); }
    catch { setMsg("复制失败：请手动选中上面的文本复制"); }
  };
  const ppt = async () => {
    setMsg("");
    if (!PPT[title]) { setMsg(`${title} PPT 在${title === "结项汇报会" ? "结项材料" : "启动材料"}页导出；导出后在会上放映，记录台只在我方笔记本上`); return; }
    try { await PPT[title](code); setMsg("会议 PPT 已导出；记录台只在我方笔记本上"); } catch (e) { setMsg(e.message || "导出失败"); }
  };
  const flip = (p) => setPicked((cur) => { const n = new Set(cur); if (n.has(p)) n.delete(p); else n.add(p); return n; });
  return (
    <div aria-label="会前">
      {!m && (
        <EmptyState title={`还没有${title}`} action={<button type="button" className="u-btn pri" onClick={onStart}>开始会议</button>}>
          会前把议程、分工、预读件备好；开会时切到“会上 · 记录台”逐条过。
        </EmptyState>
      )}
      <div className="row g12 wrap ai-s mt8">
        <div className="pnl pad f1" aria-label={light ? "议题" : "议程"}>
          <div className="sb"><h3 className="h3">{light ? "议题" : "议程"}</h3><span className="sub">{light ? "来自我的任务、回收台账与风险" : "由会议模板与本场待确认事项生成"}</span></div>
          {light && prep ? <AgendaEditor key={prep.at || "draft"} code={code} kind={kind} prep={prep} onSaved={setPrep} />
            : <ol className="mt6 lh19">{agenda.map((a) => <li key={a}>{a}</li>)}</ol>}
          <AgendaChart agenda={agenda} />{/* issue 2035：月度例会同样出议题结构图（60-v10 p59-monthly） */}
        </div>
        {/* issue 2035（60-v10 p59-monthly）：月度例会也有参会与分工、通知文本；只是不导出离线记录表和会议 PPT */}
        {(
          <div className="pnl pad f1" aria-label="参会与分工">
            <div className="sb"><h3 className="h3">参会与分工</h3><span className="sub">{date || "会期待定"}</span></div>
            {prep ? <RolesPanel code={code} kind={kind} prep={prep} onSaved={setPrep} />
              : <><RolesTable roles={{}} /><div className="sub mt6">分工读取中；读不到时稍后刷新再定。</div></>}
            {pre.length > 0 && <div className="sub mt8">预读件</div>}
            {pre.map((p) => (
              <label key={p} className="row g6"><input type="checkbox" checked={picked.has(p)} onChange={() => flip(p)} />{p}</label>
            ))}
            <pre className="mt8 notice-txt" aria-label="通知文本">{text}</pre>
            <div className="row g8 mt6">
              <button type="button" className="u-btn sm" onClick={copy}>复制通知文本</button>
              {!light && <button type="button" className="u-btn sm" onClick={() => (onOffline ? onOffline() : setMsg("会上离线记录表导出接口待上线，现场先用记录台在线记"))}>导出离线记录表</button>}
              {!light && <button type="button" className="u-btn sm" onClick={ppt}>导出会议 PPT</button>}
              {msg && <span className="sub" role="status">{msg}</span>}
            </div>
            <div className="sub mt8">预判问答只读：由报告与客户沟通工作台产出，这里不另起草。</div>
          </div>
        )}
      </div>
      {children}
    </div>
  );
}

// 会上 · 记录台：逐条过，↑↓ 切换、1～4 处置（确认 / 改为… / 待定 / 记为变更），速记选一个标签就记一条
export function MeetingRecorder({ m, notes, locked, onMark, onNote, onTag, onExport }) {
  const items = m.items;
  const [i, setI] = useState(0);
  const [chg, setChg] = useState(false);
  const [val, setVal] = useState("");
  const [text, setText] = useState("");
  const it = items[Math.min(i, items.length - 1)];
  const move = (d) => { setChg(false); setI((x) => Math.max(0, Math.min(items.length - 1, x + d))); };
  const disp = async (d) => {
    if (locked || !it) return;
    if (d === "改为") { setVal(it.value || ""); setChg(true); return; }
    const ok = d === "记为变更" ? await onTag(it, { as_change: true }) : await onMark(it, d === "确认" ? "confirm" : "pending");
    if (ok) move(1);
  };
  const saveChange = async () => { if (val.trim() && await onMark(it, "change", val.trim())) move(1); };
  const onKey = (e) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(e.target.tagName)) return;
    if (e.key === "ArrowDown") { e.preventDefault(); move(1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); move(-1); }
    else if (DISP[Number(e.key) - 1]) { e.preventDefault(); disp(DISP[Number(e.key) - 1]); }
  };
  const quick = async (tag) => { if (text.trim() && await onNote(text.trim(), tag)) setText(""); };
  if (!items.length) return <EmptyState title="本场没有待确认事项">会上只记速记，会后在回流预览核对去向。</EmptyState>;
  let grp = "";
  return (
    <section className="rec-grid" tabIndex={0} aria-label="会上记录台" onKeyDown={onKey}>
      <ol className="lst rec-l" aria-label="待确认事项">
        {items.map((x, n) => {
          const head = x.category_name !== grp ? (grp = x.category_name) : "";
          const d = dispOf(x);
          return (
            <li key={x.id}>
              {head && <div className="sub mt6">{x.category} {head}</div>}
              <button type="button" className={`rec-i${n === i ? " on" : ""}`} aria-current={n === i || undefined} onClick={() => { setChg(false); setI(n); }}>
                {n + 1}. {x.label}{d && <> <StatusChip tone={DTONE[d]}>{d}</StatusChip></>}
              </button>
            </li>
          );
        })}
      </ol>
      <div>
        <div className="row g8 sub">第 {i + 1} 项 / 共 {items.length} 项
          <span className="kbd">↑</span><span className="kbd">↓</span> 切换 · <span className="kbd">1</span>～<span className="kbd">4</span> 处置
          <span className="f1" />
          <button type="button" className="u-btn sm" onClick={() => move(-1)}>上一项</button>
          <button type="button" className="u-btn sm" onClick={() => move(1)}>下一项</button>
        </div>
        <div className="pnl pad mt8" aria-label="当前一项">
          <span className="u-chip c-n">{it.category} {it.category_name}</span> <b>{it.label}</b>
          <div className="mt6">建议：{it.suggested || "（无建议值）"}{it.result === "change" && it.value && ` · 已改为：${it.value}`}</div>
        </div>
        {!locked && (
          <div className="row g6 mt8" role="group" aria-label="处置">
            {DISP.map((d, n) => (
              <button key={d} type="button" className={`u-btn${dispOf(it) === d ? " on" : ""}`} onClick={() => disp(d)}>{n + 1} · {d}{d === "改为" && "…"}</button>
            ))}
          </div>
        )}
        {chg && (
          <input className="inp w100 mt6" autoFocus value={val} aria-label="改为什么" placeholder="改为什么？回车保存"
            onChange={(e) => setVal(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") saveChange(); }} />
        )}
        {!locked && (
          <div className="pnl pad mt12" aria-label="速记">
            <div className="sub">速记（随手记，选一个标签就记一条；勿填口令、IP、个人信息）</div>
            <textarea className="inp w100 mt6" rows={2} value={text} aria-label="速记内容" placeholder="例如：客户希望路线图按季度排"
              onChange={(e) => setText(e.target.value)} />
            <div className="row g6 mt6">
              {TAGS.map((t) => <button key={t} type="button" className="u-btn sm" disabled={!text.trim()} onClick={() => quick(t)}>{t}</button>)}
            </div>
          </div>
        )}
        <ul className="lst mt8" aria-label="速记列表">
          {notes.slice(-6).map((x) => (
            <li key={x.id}>{tagsOf(x).map((t) => <StatusChip key={t} tone="meeting">{t}</StatusChip>)} {x.value}</li>
          ))}
          {!notes.length && <li className="sub">还没有速记</li>}
        </ul>
        <div className="sub mt8">记录台只在我方笔记本显示，不投屏。现场不能联网：
          {onExport ? <button type="button" className="u-btn sm" onClick={onExport}>导出离线记录表</button> : "会前导出离线记录表"}，会后导入等同在线记录。</div>
      </div>
    </section>
  );
}

const RF_PS = 10;   // issue 2034：回流预览每页 10 条（60-v10 rf-pg 分页）
// 会后 · 回流预览：每条去向可改，一键提交（一次提交、一个事务，任一去处失败整批回滚）；待定默认进离线确认表
export function ReflowPreview({ code, m, onDone }) {
  const [rows, setRows] = useState(null);
  const [fail, setFail] = useState(null);
  const [tick, setTick] = useState(0);
  const [submitted, setSubmitted] = useState(m.reflow_at || "");
  const [ask, setAsk] = useState(false);
  const [msg, setMsg] = useState("");
  const [pg, setPg] = useState(0);
  useEffect(() => {
    let live = true;
    setFail(null);
    Promise.resolve().then(() => api.meetingReflow(code, m.id))
      .then((r) => { if (live) { setRows(r.rows || []); setSubmitted(r.submitted_at || ""); } })
      .catch((e) => { if (live) setFail(e || new Error("取数失败")); });   // 取数失败显式报错，不再本地假预览
    return () => { live = false; };
  }, [code, m.id, tick]);
  if (fail) return fail.status === 404 ? <ProjectLoading code={code} error={fail} /> : <LoadFail what="回流预览" onRetry={() => setTick((n) => n + 1)} />;
  if (!rows) return null;
  const cnt = countDest(rows);
  const setDest = (id, dest) => setRows((cur) => cur.map((r) => (r.id === id ? { ...r, dest } : r)));
  const commit = async () => {
    setAsk(false);
    setMsg("");
    try {
      const r = await api.meetingReflowCommit(code, m.id, rows.map(({ id, dest }) => ({ id, dest })));
      setSubmitted(r?.submitted_at || "刚刚");
      setMsg("回流已提交：全景字段生成新修订（来源 = 会议条目），其余进对应台账");
      onDone?.();
    } catch (e) { setMsg(e.message || "提交失败，整批未写入"); }
  };
  return (
    <div className="pnl pad mb12" aria-label="回流预览">
      <div className="sb"><h3 className="h3">回流预览</h3><span className="sub">{Object.entries(cnt).map(([k, n]) => `${k} ${n}`).join(" · ") || "共 0 条"}</span></div>
      <div className="sub mt6 mb8">Agent 只给建议去向，每条都可以改；会上已确认的直接写进项目全景并记入纪要，待定进离线确认表。</div>
      {!rows.length ? <EmptyState title="会上还没记任何条目">在“会上 · 记录台”逐条处置或速记后再回来看。</EmptyState> : (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>序</th><th>会上记的</th><th>类别</th><th>记为</th><th>去向（可改）</th></tr></thead>
            <tbody>
              {rows.slice(pg * RF_PS, pg * RF_PS + RF_PS).map((r, n) => (
                <tr key={r.id} data-row={r.id}>
                  <td>{pg * RF_PS + n + 1}</td>
                  <td>{r.text}{r.value && <div className="sub">改为：{r.value}</div>}</td>
                  <td>{r.category ? `${r.category} ${r.category_name}` : <span className="sub">速记</span>}</td>
                  <td>{r.disp && <StatusChip tone={DTONE[r.disp]}>{r.disp}</StatusChip>}{(r.tags || []).map((t) => <StatusChip key={t} tone="meeting">{t}</StatusChip>)}</td>
                  <td>
                    <select className="inp" value={r.dest} aria-label={`去向：${r.text}`} onChange={(e) => setDest(r.id, e.target.value)}>
                      {DEST.map((d) => <option key={d}>{d}</option>)}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > 0 && (
        <div className="row g8 mt6 sub" aria-label="回流分页">第 {pg * RF_PS + 1}–{Math.min(rows.length, pg * RF_PS + RF_PS)} 条 / 共 {rows.length} 条
          <button type="button" className="u-btn sm" disabled={!pg} onClick={() => setPg(pg - 1)}>上一页</button>
          <button type="button" className="u-btn sm" disabled={(pg + 1) * RF_PS >= rows.length} onClick={() => setPg(pg + 1)}>下一页</button>
        </div>
      )}
      <div className="row g8 mt8">
        {submitted && <StatusChip tone="ok">已提交 · {submitted}</StatusChip>}
        {msg && <span className="sub" role="status">{msg}</span>}
        <span className="f1" />
        <button type="button" className="u-btn pri" disabled={!rows.length} onClick={() => setAsk(true)}>提交回流</button>
      </div>
      {ask && (
        <dialog open className="confirm-dlg pnl pad" aria-label="提交回流" onCancel={(e) => { e.preventDefault(); setAsk(false); }}>
          <h2 className="h2">提交回流</h2>
          <p>一次提交、一个事务：任一去处写入失败，整批回滚。{submitted && "本场已提交过，再次提交只追加更正。"}</p>
          <div className="tbl-wrap">
            <table className="tbl">
              <thead><tr><th>去处</th><th>条数</th></tr></thead>
              <tbody>{Object.entries(cnt).map(([k, n]) => <tr key={k}><td>{k}</td><td>{n}</td></tr>)}</tbody>
            </table>
          </div>
          <div className="row je mt8">
            <button type="button" className="u-btn" onClick={() => setAsk(false)}>取消</button>
            <button type="button" className="u-btn confirm-ok" onClick={commit}>确认提交</button>
          </div>
        </dialog>
      )}
    </div>
  );
}

// 二次汇报：第 N 次与上一次的修订对照页（只列改过的地方）
export function Revision({ round, rows }) {
  return (
    <div className="pnl pad mb12" aria-label="修订对照">
      <div className="sb"><b>修订对照（第 {round} 次 对 第 {round - 1} 次）</b><span className="sub">只列改过的地方 · {rows.length} 处</span></div>
      {!rows.length ? <div className="sub mt6">两次之间没有改动。</div> : (
        <div className="tbl-wrap">
          <table className="tbl">
            <thead><tr><th>条目</th><th>第 {round - 1} 次</th><th>第 {round} 次</th></tr></thead>
            <tbody>{rows.map((r) => <tr key={r.key}><td>{r.label}</td><td>{r.before}</td><td>{r.after}</td></tr>)}</tbody>
          </table>
        </div>
      )}
    </div>
  );
}
