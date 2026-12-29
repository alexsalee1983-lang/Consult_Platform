// 六期 A241（#1598）：调研准备 › 问卷页签，页面上直接增删改（总成 v3.5 5.13.2，演示 60-v10 `p59-survey-prep?tab=q`）。
// 按部门分页签，一题一行；点题行内改 题干 / 闭合选项 / 建议填写角色 / 跳题条件；拖动左侧把手排序（键盘 Alt+↑/↓ 等价）；
// 加题三种：从题库挑（按本部门检查点过滤）/ 让 Agent 按检查点出题（后台起草，草稿确认后生效）/ 手写（必须挂检查点）；
// 删题只靠问卷取证时弹“覆盖会下降，改成访谈吗？”三选；人改过的标“人改”；已发放后页签头“v2 · 改动 N 题 · 只增量补发”，
// “生成增量补发件”只含改动的题。数据只来自 survey/q 接口（survey_prep_items 唯一源），不另存。
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { WAIT_TEXT, useModelDown } from "../modelStatus.js";
import { optimistic, useVirtual } from "../speed.js";
import { LoadFail, Loading, SaveFail } from "./common.jsx";
import { EmptyState, StatusChip } from "./kit.jsx";

const px = (n) => `${n}px`;   // 虚拟化占位行高（只经自定义属性传，issue 1406 口径）

const optText = (opts) => (opts || []).map((o) => o.text || o.label).filter(Boolean).join(" / ");
const splitOpts = (s) => s.split(/\s*[/／]\s*/).map((x) => x.trim()).filter(Boolean);

function RowEdit({ row, onSave, onCancel }) {
  const [f, setF] = useState({ text: row.text, options: optText(row.options), role: row.role, skip_if: row.skip_if });
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  const save = () => onSave({ text: f.text, role: f.role, skip_if: f.skip_if,
    ...(f.options !== optText(row.options) ? { options: splitOpts(f.options) } : {}) });
  return (
    <div className="qe-edit" aria-label={`改题 ${row.code}`}>
      <label className="field">题干<input value={f.text} onChange={set("text")} /></label>
      <label className="field">闭合选项（从低到高，用 / 分隔；开放题留空）<input value={f.options} onChange={set("options")} /></label>
      <label className="field">建议填写角色<input value={f.role} onChange={set("role")} /></label>
      <label className="field">跳题条件<input value={f.skip_if} onChange={set("skip_if")} placeholder="例：选“没有”跳到 PRC.02" /></label>
      <div className="row mt8">
        <button type="button" className="u-btn sm pri" onClick={save}>保存</button>
        <button type="button" className="u-btn sm" onClick={onCancel}>取消</button>
        <span className="sub">改过的题标“人改”；已发放的问卷只增量补发改动的题。</span>
      </div>
    </div>
  );
}

function AddPanel({ code, dept, kind, onDone, onCancel, setMsg }) {
  const [bank, setBank] = useState(null);
  const [f, setF] = useState({ text: "", control: "", options: "", role: "" });
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value });
  useEffect(() => {
    if (kind !== "bank") return;
    Promise.resolve().then(() => api.surveyQBank(code, dept)).then(setBank).catch(() => setBank([]));
  }, [code, dept, kind]);
  const post = (body, ok) => api.surveyQAdd(code, { dept, ...body }).then((v) => { setMsg({ ok }); onDone(v); })
    .catch((e) => setMsg({ err: e.message || "加题失败" }));
  if (kind === "bank") return (
    <div className="qe-add" aria-label="从题库加题">
      <div className="sub mb8">按本部门已挂检查点过滤（本部门还没有题时列本产品全部题库题）。</div>
      {bank === null ? <Loading /> : bank.length === 0 ? <div className="sub">题库里没有可加的题</div> : (
        <div className="tbl-wrap">
          <table className="tbl"><tbody>
          {bank.map((q) => (
            <tr key={q.qid}><td>{q.text}</td><td className="sub">{q.control}</td>
              <td><button type="button" className="u-btn sm" onClick={() => post({ source: "bank", qid: q.qid }, `已从题库加入 ${q.qid}`)}>加入</button></td></tr>
          ))}
        </tbody></table></div>
      )}
      <button type="button" className="u-btn sm mt8" onClick={onCancel}>关闭</button>
    </div>
  );
  if (kind === "agent") return (
    <div className="qe-add" aria-label="Agent 出题">
      <label className="field">检查点<input value={f.control} onChange={set("control")} placeholder="例：SOC.PRC.03" /></label>
      <div className="sub mt8">调研访谈 Agent 出措辞，程序按评分锚定生成选项；结果作为草稿行插入，你确认后生效。</div>
      <div className="row mt8">
        <button type="button" className="u-btn sm pri" disabled={!f.control.trim()}
          onClick={() => post({ source: "agent", control: f.control }, "Agent 正在起草，草稿出来后请确认")}>生成</button>
        <button type="button" className="u-btn sm" onClick={onCancel}>取消</button>
      </div>
    </div>
  );
  return (
    <div className="qe-add" aria-label="手写一题">
      <label className="field">题干<input value={f.text} onChange={set("text")} /></label>
      <label className="field">检查点（必填）<input value={f.control} onChange={set("control")} /></label>
      <label className="field">闭合选项（从低到高，用 / 分隔，按顺序锚定 1～n 级）<input value={f.options} onChange={set("options")} /></label>
      <label className="field">建议填写角色<input value={f.role} onChange={set("role")} /></label>
      <div className="row mt8">
        <button type="button" className="u-btn sm pri" disabled={!f.text.trim() || !f.control.trim()}
          onClick={() => post({ source: "manual", text: f.text, control: f.control, role: f.role,
            ...(f.options.trim() ? { options: splitOpts(f.options) } : {}) }, "已加入手写题，标“人改”")}>加入</button>
        <button type="button" className="u-btn sm" onClick={onCancel}>取消</button>
      </div>
    </div>
  );
}

function DeleteAsk({ code, row, impact, onDone, onCancel, setMsg }) {
  const [reason, setReason] = useState("");
  const go = (choice) => api.surveyQRemove(code, row.id, { choice, reason })
    .then((v) => { setMsg({ ok: choice === "interview" ? `已改成访谈：检查点 ${row.control} 转入访谈“要证据”` : `已删除 ${row.code}` }); onDone(v); })
    .catch((e) => setMsg({ err: e.message || "删除失败" }));
  return (
    <div className="note-amber mt8" role="alertdialog" aria-label={`删题 ${row.code}`}>
      {impact?.questionnaire_only
        ? <div>检查点 {row.control} 只靠问卷取证：{impact.prompt}</div>
        : <div>检查点 {row.control} 还有别的取证方式，删掉不影响覆盖。</div>}
      <label className="field mt8">理由（仍删除时必填）<input value={reason} onChange={(e) => setReason(e.target.value)} /></label>
      <div className="row mt8">
        {impact?.questionnaire_only && <button type="button" className="u-btn sm pri" onClick={() => go("interview")}>改成访谈</button>}
        <button type="button" className="u-btn sm" disabled={!reason.trim()} onClick={() => go("delete")}>仍删除</button>
        <button type="button" className="u-btn sm" onClick={onCancel}>取消</button>
      </div>
    </div>
  );
}

export default function QuestionnaireEditor({ code }) {
  const [d, setD] = useState(null);
  const [bad, setBad] = useState(false);
  const [at, setAt] = useState(null);
  const [edit, setEdit] = useState(null);
  const [add, setAdd] = useState("");
  const [del, setDel] = useState(null);
  const [drag, setDrag] = useState(null);
  const [msg, setMsg] = useState({});
  const down = useModelDown();
  const dRef = useRef(d);
  dRef.current = d;   // 回滚点取提交时的当前值
  const load = useCallback(() => {
    setBad(false);
    Promise.resolve().then(() => api.surveyQ(code)).then(setD).catch(() => setBad(true));
  }, [code]);
  useEffect(load, [load]);
  // issue 2195（总成 2.7）：本部门超 100 题只渲染可见窗口；拖动 / 键盘排序仍按全表下标（start + i）
  const curRows = ((d?.depts || []).find((t) => t.dept === at) || d?.depts?.[0])?.rows || [];
  const vr = useVirtual(curRows.length, { rowH: 64, height: 640 });
  if (bad) return <LoadFail what="问卷" onRetry={load} />;
  if (!d) return <Loading />;
  const tabs = d.depts || [];
  if (!tabs.some((t) => t.rows.length) && !tabs.length) return <EmptyState title="还没有问卷题">先在信息源地图生成取证计划。</EmptyState>;
  const cur = tabs.find((t) => t.dept === at) || tabs[0];
  const done = (v) => { if (v?.depts) setD(v); else load(); setEdit(null); setAdd(""); setDel(null); };
  const fail = (e) => setMsg({ err: e.message || "保存失败" });
  // issue 2194（总成 2.7）：改题乐观更新——行内先显示新题并标“人改”，服务端返回整份问卷再覆盖；失败回滚并给“没保存上 · 原因 · 重试”
  const save = (row, body) => {
    setEdit(null); setMsg({});
    const opts = body.options ? body.options.map((t, i) => ({ key: String.fromCharCode(65 + i), level: i + 1, text: t })) : null;
    const patch = (r) => (r.id === row.id ? { ...r, ...body, options: opts || r.options, human: true } : r);
    return optimistic({
      prev: dRef.current, page: `/project/${code}/prep`, action: "survey.edit",
      set: (v) => { if (v?.depts) setD(v); else load(); },
      apply: (x) => ({ ...x, depts: x.depts.map((t) => ({ ...t, rows: t.rows.map(patch) })) }),
      commit: () => api.surveyQEdit(code, row.id, body),
    }).then((r) => setMsg(r.ok ? { ok: `已保存 ${row.code}，标“人改”` } : { err: r.message, retry: () => save(row, body) }));
  };
  const move = (ids) => api.surveyQOrder(code, cur.dept, ids).then(done).catch(fail);
  const ids = cur.rows.map((r) => r.id);
  const shift = (i, k) => {
    const j = i + k;
    if (j < 0 || j >= ids.length) return;
    const n = [...ids];
    [n[i], n[j]] = [n[j], n[i]];
    move(n);
  };
  const onKey = (i) => (e) => {
    if (!e.altKey || (e.key !== "ArrowUp" && e.key !== "ArrowDown")) return;
    e.preventDefault();
    shift(i, e.key === "ArrowUp" ? -1 : 1);
  };
  const drop = (i) => {
    if (drag === null || drag === i) return;
    const n = [...ids];
    const [x] = n.splice(drag, 1);
    n.splice(i, 0, x);
    setDrag(null);
    move(n);
  };
  const askDel = (row) => api.surveyQImpact(code, row.id).then((imp) => setDel({ row, imp })).catch(fail);
  const confirm = (row, accept) => api.surveyQConfirm(code, row.id, accept)
    .then((v) => { setMsg({ ok: accept ? `已确认 Agent 草稿 ${row.code}` : "已放弃 Agent 草稿" }); done(v); }).catch(fail);
  const incr = () => api.surveyQIssue(code, cur.dept, "delta")
    .then(() => { setMsg({ ok: `已生成增量补发件（${cur.name} v${cur.version}，${cur.changed} 题）` }); load(); }).catch(fail);
  return (
    <section aria-label="问卷 · 按部门">
      <div className="sb mb8">
        <div className="row assist-seg" role="group" aria-label="部门">
          {tabs.map((t) => (
            <button key={t.dept || "_"} type="button" aria-pressed={t === cur} className={`u-btn sm${t === cur ? " on" : ""}`}
              onClick={() => { setAt(t.dept); setEdit(null); setDel(null); setAdd(""); }}>{t.name}（{t.rows.length}）
              {t.stale && <span className="u-chip c-a" data-testid="qstale">需更新</span>}</button>
          ))}
        </div>
        <span className="sub" data-testid="qver">{cur.label}</span>
      </div>
      {cur.stale && <div className="note-amber mb8" role="note" data-testid="qstale-why">
        <span className="u-chip c-a">需更新</span> {cur.stale}（总成 2.12 第 4 条：改完题或发放后角标消失）</div>}
      <div className="sub mb8">一题一行；点题直接改：题干、闭合选项、建议填写角色、跳题条件；拖动左侧把手排序（键盘 Alt+↑/↓）。</div>
      {msg.ok && <div className="sub ok-msg mb8" role="status">{msg.ok}</div>}
      {msg.err && (msg.retry ? <SaveFail msg={msg.err} onRetry={msg.retry} />
        : <div className="err sub mb8" role="alert">{msg.err}</div>)}
      {cur.rows.length === 0 && <div className="sub mb8">本部门还没有题，用下面三种方式加题。</div>}
      <ol className="qe-list" {...vr.box}>
        {vr.padTop > 0 && <li aria-hidden="true" className="vpad" style={{ "--vpad": px(vr.padTop) }} />}
        {cur.rows.slice(vr.start, vr.end).map((r, k) => { const i = vr.start + k; return (
          <li key={r.id} className={`qe-row${drag === i ? " drag" : ""}`} draggable={!r.draft}
            onDragStart={() => setDrag(i)} onDragOver={(e) => e.preventDefault()} onDrop={() => drop(i)}>
            <span role="button" tabIndex={0} className="qe-hd" title="拖动排序（Alt+↑/↓）" aria-label={`排序 ${r.code}`} onKeyDown={onKey(i)}>⋮⋮</span>
            <div className="qe-body">
              {edit === r.id ? <RowEdit row={r} onSave={(b) => save(r, b)} onCancel={() => setEdit(null)} /> : (
                <button type="button" className="tbl-btn" disabled={r.draft} onClick={() => setEdit(r.id)}>
                  {r.drafting ? (down ? WAIT_TEXT : "起草中…") : r.text}
                </button>
              )}
              <div className="sub">
                {r.options.length ? optText(r.options) : "开放题"}
                {r.role && ` · 建议填写：${r.role}`}{r.skip_if && ` · 跳题：${r.skip_if}`} · 检查点：{r.control || "未挂"}
              </div>
            </div>
            <div className="row">
              {r.human && <StatusChip tone="warn">人改</StatusChip>}
              {r.changed && <StatusChip tone="info">本版改动</StatusChip>}
              {r.draft && !r.drafting && <>
                <StatusChip tone="info">Agent 草稿</StatusChip>
                <button type="button" className="u-btn sm pri" onClick={() => confirm(r, true)}>确认</button>
                <button type="button" className="u-btn sm" onClick={() => confirm(r, false)}>放弃</button>
              </>}
              {!r.draft && <button type="button" className="u-btn sm" aria-label={`删题 ${r.code}`} onClick={() => askDel(r)}>删</button>}
            </div>
            {del?.row.id === r.id && <DeleteAsk code={code} row={r} impact={del.imp} onDone={done} onCancel={() => setDel(null)} setMsg={setMsg} />}
          </li>
        ); })}
        {vr.padBottom > 0 && <li aria-hidden="true" className="vpad" style={{ "--vpad": px(vr.padBottom) }} />}
      </ol>
      {add && <AddPanel code={code} dept={cur.dept} kind={add} onDone={done} onCancel={() => setAdd("")} setMsg={setMsg} />}
      <div className="row mt8 qe-acts">
        <button type="button" className="u-btn sm" onClick={() => setAdd("bank")}>+ 从题库加题</button>
        <button type="button" className="u-btn sm" onClick={() => setAdd("agent")}>+ Agent 出题</button>
        <button type="button" className="u-btn sm" onClick={() => setAdd("manual")}>+ 手写一题</button>
        <span className="qe-sp" />
        <button type="button" className="u-btn sm pri" disabled={!cur.issued || !cur.changed} onClick={incr}
          title={cur.issued ? "只含发放后新增或改过的题" : "本部门问卷还没发放"}>生成增量补发件</button>
      </div>
    </section>
  );
}
