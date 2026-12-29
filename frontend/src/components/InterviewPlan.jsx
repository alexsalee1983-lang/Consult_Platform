import { useCallback, useEffect, useState } from "react";
import ClientFileBench from "./ClientFileBench.jsx";
import { api } from "../api.js";
import { byDay, calWeeks, inBlackout, mondayOf, moveTo, patchAt, same, scheduleBody, sorted, weekDays, weekTitle } from "../survey/interview.js";
import { mmdd } from "../fmt.js";
import { EmptyState } from "./kit.jsx";
import { scheduleConflicts } from "../closeoutTeam.js";

// 六期 A106：输入页“访谈”页签。受访名单、现场窗口、不可用时段取自已确认的启动会回流（A103），
// 平台自动排日程，顾问拖动或改时间后保存（与自动排的差异计数记 B73 候选），一键发客户接口人确认，
// 登记确认后回填主计划；访谈计划与提纲（一角色一卡）可下载 Word。
// #1297：提纲卡标控制项覆盖，日程只列覆盖不足的场次给人看，覆盖够的自动通过。
const WD = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
const STEPS = ["自动排", "拖动调整", "保存", "发客户接口人确认", "登记确认 · 回填主计划"];

// view="schedule" | "outline"：六期 #1179 访谈准备页按页签只显示一面，不再套一层页签
export default function InterviewPlan({ code, view, onSaved, onDownloaded }) {
  const [own, setTab] = useState("schedule");
  const tab = view || own;
  const [inputs, setInputs] = useState(null);
  const [win, setWin] = useState({ start: "", end: "" });
  const [saved, setSaved] = useState(null);
  const [work, setWork] = useState([]);
  const [auto, setAuto] = useState(null);         // 刚自动排的基线，保存时一并带上
  const [unscheduled, setUnscheduled] = useState([]);
  const [entries, setEntries] = useState(null);
  const [outline, setOutline] = useState(null);
  const [drag, setDrag] = useState(null);
  const [msg, setMsg] = useState({});
  const [busy, setBusy] = useState(false);
  const [wk, setWk] = useState(null);           // issue 2422：周历当前第几周（null = 第一场所在的周）
  const [cap, setCap] = useState(null);         // issue 1531：客户排期上限（每部门每周小时）+ 每日现场场次上限

  const adopt = useCallback((s) => {
    setSaved(s);
    onSaved?.(s);   // A242：日程页签的版本行读保存记录
    setWork(s?.sessions || []);
    if (s?.status === "confirmed") api.interviewPlanEntries(code).then((r) => setEntries(r?.entries || [])).catch(() => setEntries(null));
    else setEntries(null);
  }, [code, onSaved]);

  useEffect(() => {
    api.interviewInputs(code).then((r) => {
      setInputs(r);
      if (r?.window) setWin(r.window);
      api.interviewOutline(code, (r?.people || []).map((p) => p.role)).then(setOutline).catch(() => setOutline(null));
    }).catch((e) => setMsg({ err: e.message }));
    api.interviewSaved(code).then(adopt).catch(() => adopt(null));
    api.clientSchedule(code).then(setCap).catch(() => setCap(null));
  }, [code, adopt]);

  async function run(fn) {
    setBusy(true);
    setMsg({});
    try {
      await fn();
    } catch (e) {
      setMsg({ err: e.message });
    } finally {
      setBusy(false);
    }
  }

  const autoPlan = () => {
    const body = scheduleBody(inputs, win);
    if (body.error) return setMsg({ err: body.error });
    return run(async () => {
      const r = await api.interviewSchedule(code, body);
      setWork(r.sessions);
      setAuto(r.sessions);
      setUnscheduled(r.unscheduled || []);
      setMsg({ ok: `已自动排 ${r.counts.sessions} 场、${r.counts.days} 天${r.counts.unscheduled ? `，${r.counts.unscheduled} 人没排上` : ""}；拖动或改时间后保存` });
    });
  };
  const save = () => run(async () => {
    const r = await api.interviewSave(code, { sessions: sorted(work), auto, base_rev: saved ? saved.rev : 0 });
    setAuto(null);
    adopt(r);
    const c = r.changes || {};
    setMsg({ ok: `已保存 ${r.sessions.length} 场；相对自动排：挪动 ${c.moved || 0}、新增 ${c.added || 0}、删除 ${c.removed || 0}` });
  });
  const send = () => run(async () => { adopt(await api.interviewSend(code)); setMsg({ ok: "已登记发客户接口人确认；对方回复后在这里登记" }); });
  // issue 1825：下载日程给客户确认 = 下载 + 外发登记（后端登记，这里只提示并让版本行重读外发登记）
  const downloadPlan = (fmt) => run(async () => {
    const r = await api.interviewDownload(code, fmt);
    setMsg({ ok: `已下载 ${r.name}，已自动外发登记（本版第 ${r.version || 1} 次导出）；文件经公司渠道交客户接口人` });
    onDownloaded?.();
  });
  const confirm = () => run(async () => {
    adopt(await api.interviewConfirm(code, dirty ? sorted(work) : null));
    setMsg({ ok: dirty ? "已按客户调整后的日程登记确认" : "已登记客户确认" });
  });

  const dirty = work.length > 0 && !same(work, saved?.sessions);
  const conflicts = scheduleConflicts(work, cap);
  const people = inputs?.people || [];
  const st = saved?.status;
  // issue 2422：周历（一周一屏；默认显示第一场所在的周）
  const weeks = calWeeks(work, win);
  const firstWk = work.length ? Math.max(0, weeks.indexOf(mondayOf(sorted(work)[0].date))) : 0;
  const w = Math.min(wk ?? firstWk, Math.max(0, weeks.length - 1));
  const days = weeks.length ? weekDays(weeks[w], work) : [];
  const perDay = new Map(byDay(work));
  const overDays = new Set(conflicts.filter((x) => x.kind === "day").map((x) => x.key.slice(1)));

  return (
    <section className="pnl pad g8" aria-label="访谈">
      <div className="sb">
        <h2 className="h2">{view === "outline" ? `访谈提纲${outline?.counts?.roles ? `（${outline.counts.roles} 个角色）` : ""}` : view === "schedule" ? "访谈日程" : "访谈"}</h2>
        {saved && <span className={`u-chip ${st === "confirmed" ? "c-g" : st === "sent" ? "c-c" : ""}`}>{saved.status_name}</span>}
      </div>
      {!view && (
        <div className="u-tabs">
          <button className={tab === "schedule" ? "on" : ""} onClick={() => setTab("schedule")}>日程</button>
          <button className={tab === "outline" ? "on" : ""} onClick={() => setTab("outline")}>提纲 {outline?.counts?.roles ?? ""}</button>
        </div>
      )}
      {msg.err && <div className="err sub">{msg.err}</div>}
      {msg.ok && <div className="sub ok-msg">{msg.ok}</div>}

      {tab === "schedule" && (
        <>
          <ol className="in-steps">{STEPS.map((s) => <li key={s}><b>{s}</b></li>)}</ol>
          {inputs && !inputs.meeting_id && (
            <div className="note-amber" role="status">还没有已确认的启动会回流：受访名单、现场窗口和不可用时段在启动会上确认后自动带入。</div>
          )}
          <div className="row wrap">
            <span className="sub">受访名单 {people.length} 人{(inputs?.blackout || []).length ? ` · 不可用时段 ${inputs.blackout.length} 段` : ""}</span>
            <label className="sub">现场窗口
              <input className="inp" type="date" aria-label="现场窗口开始" value={win.start || ""} onChange={(e) => setWin({ ...win, start: e.target.value })} />
              ～
              <input className="inp" type="date" aria-label="现场窗口结束" value={win.end || ""} onChange={(e) => setWin({ ...win, end: e.target.value })} />
            </label>
            <button className="u-btn sm" disabled={busy} onClick={autoPlan}>自动排{work.length ? "（覆盖当前）" : ""}</button>
          </div>
          {(inputs?.unparsed || []).length > 0 && (
            <div className="sub">启动会名单里这些行认不出“姓名 · 角色”，没有排：{inputs.unparsed.join("、")}</div>
          )}
          {unscheduled.length > 0 && (
            <ul className="lst">{unscheduled.map((u) => <li key={u.name + u.role} className="sb"><span>{u.name} · {u.role}</span><span className="sub">{u.reason}</span></li>)}</ul>
          )}

          {work.length > 0 && (
            <section className="pnl pad g8" aria-label="周历">
              <div className="sb">
                <b>{weekTitle(weeks[w], w, weeks.length)}</b>
                {weeks.length > 1 && (
                  <span className="row assist-seg" role="group" aria-label="切周">
                    {weeks.map((m, i) => <button key={m} type="button" className={`u-btn sm${i === w ? " on" : ""}`} aria-pressed={i === w}
                      onClick={() => setWk(i)}>第 {i + 1} 周</button>)}
                  </span>
                )}
                <span className="sub">拖动场次卡片改期，或在卡片里改日期与时间；放下后自动查冲突</span>
              </div>
              <div className={`wkcal${days.length > 5 ? " d7" : ""}`}>
                {days.map((day, k) => {
                  const busy = inBlackout(day, inputs?.blackout);
                  const over = overDays.has(day);
                  return (
                    <div key={day} className={`wk-day${busy ? " busy" : ""}${over ? " over" : ""}`} aria-label={`访谈日 ${day}`}
                      onDragOver={(e) => e.preventDefault()}
                      onDrop={(e) => { e.preventDefault(); if (drag !== null) setWork(moveTo(work, drag, day)); setDrag(null); }}>
                      <div className="wk-h"><span>{WD[k]} <span className="mono">{mmdd(day)}</span></span>{busy && <span className="sub">客户不可用</span>}</div>
                      {(perDay.get(day) || []).map(({ s, i }) => (
                        <div key={i} className={`wk-ev${over ? " conf" : ""}`} draggable onDragStart={() => setDrag(i)} onDragEnd={() => setDrag(null)}
                          title="拖到另一天，或直接改日期与时间">
                          <b>{s.name}</b><span className="sub">{s.role} · <span className="mono">{s.start}</span></span>
                          <input className="inp" type="date" aria-label={`${s.name} 日期`} value={s.date}
                            onChange={(e) => e.target.value && setWork(moveTo(work, i, e.target.value))} />
                          <span className="row">
                            <input className="inp" type="time" aria-label={`${s.name} 开始`} value={s.start}
                              onChange={(e) => setWork(patchAt(work, i, { start: e.target.value }))} />
                            <input className="inp" type="time" aria-label={`${s.name} 结束`} value={s.end}
                              onChange={(e) => setWork(patchAt(work, i, { end: e.target.value }))} />
                          </span>
                        </div>
                      ))}
                    </div>
                  );
                })}
              </div>
              <div className="row wrap sub" aria-label="周历图例">
                <span className="row"><i className="wk-sq" aria-hidden="true" />访谈场次</span>
                <span className="row"><i className="wk-sq conf" aria-hidden="true" />有冲突（当日超场次上限）</span>
                <span className="row"><i className="wk-sq busy" aria-hidden="true" />客户不可用</span>
              </div>
            </section>
          )}
          {work.length > 0 && cap && (
            <div className={conflicts.length ? "note-amber" : "sub"} role="status" aria-label="日程冲突检查">
              {conflicts.length
                ? <>日程冲突 {conflicts.length} 处（含客户排期上限）：<ul className="lst">{conflicts.map((c) => <li key={c.key}>{c.text}</li>)}</ul></>
                : `日程冲突检查通过：每天不超过 ${cap.daily_max} 场，各部门每周不超过 ${cap.limit} 小时`}
            </div>
          )}
          {saved?.review?.counts?.sessions > 0 && (
            <div className="pnl pad g4" aria-label="提纲覆盖检查">
              <span className="sub">提纲覆盖检查：{saved.review.counts.auto_passed} 场覆盖够，自动通过{saved.review.counts.to_review ? `；${saved.review.counts.to_review} 场覆盖不足，请看下面` : ""}</span>
              {saved.review.to_review.length > 0 && (
                <ul className="lst">{saved.review.to_review.map((s) => (
                  <li key={`${s.name}${s.role}${s.date}${s.start}`} className="sb">
                    <span>{s.date} {s.start} · <b>{s.name}</b> · {s.role}</span>
                    <span className="sub">{s.reason}{s.missing.length ? `：${s.missing.join("、")}` : ""}</span>
                  </li>
                ))}</ul>
              )}
            </div>
          )}
          {work.length === 0 && <EmptyState title="还没有日程">点“自动排”按受访名单和现场窗口排出日程。</EmptyState>}
          {dirty && <div className="sub">有未保存的改动{st && st !== "draft" ? "：保存后回到草稿，需要重新发客户接口人确认" : ""}</div>}

          <div className="row wrap">
            <button className="u-btn pri sm" disabled={busy || !dirty} onClick={save}>保存</button>
            <button className="u-btn sm" disabled={busy || dirty || !saved?.sessions?.length || st === "confirmed"} onClick={send}>
              {st === "sent" ? "重新" : ""}发客户接口人确认
            </button>
            {["docx", "xlsx"].map((f) => (
              <button key={f} className="u-btn sm" disabled={busy || dirty || !saved?.sessions?.length || conflicts.length > 0}
                title={conflicts.length ? "先处理日程冲突再下载" : "只含时间、部门、议题、参与角色；下载即外发登记"} onClick={() => downloadPlan(f)}>
                下载日程（{f === "docx" ? "Word" : "Excel"}）
              </button>
            ))}
            {st === "sent" && (
              <button className="u-btn sm" disabled={busy} onClick={confirm}>登记客户已确认{dirty ? "（按客户调整后的日程）" : ""}</button>
            )}
          </div>
          <ClientFileBench code={code} kind="interview" title="访谈日程" disabled={busy || !saved}
            onExport={() => api.interviewExport(code)} />
          {entries && <div className="sub">已回填主计划 {entries.length} 场访谈</div>}
        </>
      )}

      {tab === "outline" && (
        <>
          {!outline?.cards?.length && <EmptyState title="还没有提纲">产品角色模板和调研包议程就绪后自动生成，不需要手写。</EmptyState>}
          {(outline?.cards || []).map((c) => (
            <div key={c.role} className="pnl pad g4" aria-label={`提纲 ${c.role}`}>
              <div className="sb">
                <b>{c.role}</b>
                <span className="sub">{c.manager ? "管理" : "执行"} · {c.minutes} 分钟{c.derived_from ? ` · 按“${c.derived_from}”派生` : ""}</span>
              </div>
              {c.coverage && (
                <div className="row wrap">
                  <span className={`u-chip ${c.coverage.ok ? "c-g" : "c-a"}`}>覆盖 {c.coverage.covered}/{c.coverage.controls}</span>
                  {!c.coverage.ok && <span className="sub">{c.coverage.reason}{c.coverage.missing.length ? `：${c.coverage.missing.join("、")}` : ""}</span>}
                </div>
              )}
              <div className="sub">{c.purpose}</div>
              {[["main", "主问题"], ["followup", "快速确认"], ["observe", "现场要看"], ["deep_dive", "深挖"]].map(([k, n]) => (c[k] || []).length > 0 && (
                <div key={k}>
                  <span className="cap">{n}</span>
                  <ul className="lst">{c[k].map((q) => <li key={q.qid}><span className="mono">{q.qid}</span> {q.text}{q.key_control ? " ★" : ""}</li>)}</ul>
                </div>
              ))}
            </div>
          ))}
        </>
      )}
    </section>
  );
}
