import { useState } from "react";
import { api } from "../api.js";
import { delivName } from "../delivNames.js";   // 六期 #920：界面只写中文名

const STATE = { submitted: ["已提交知识中心", "c-g"], skipped: ["本项目无可沉淀", "c-g"], "": ["待复盘", "c-a"] };

// 结项复盘（四期 A38，方案 8.3）：两步提交——预览去标识结果（可改、可取消勾选）→ 提交知识中心；
// “本项目无可沉淀”单独按钮、须写理由。只有项目经理能操作；未同意经验积累或严格档时只能选无可沉淀。
// 六期 A121 ㉑：上方三项数字（实际周期对计划、签字前改动率取 B73 已记的数、变更单数），成员都能看；
// 候选含改稿差异与题库改写（程序推荐，人勾选）；一两句心得选填，只有心得也可提交。
const pct = (r) => `${Math.round(r * 100)}%`;

function Summary({ s }) {
  const { cycle, edit_rate: er, change_orders: co } = s;
  const delta = cycle.delta_days > 0 ? `超 ${cycle.delta_days} 天` : cycle.delta_days < 0 ? `提前 ${-cycle.delta_days} 天` : "按计划";
  const endNote = cycle.end_source === "today" ? "（未结项，算到今天）" : "";
  return (
    <ul className="lst" aria-label="复盘数字">
      <li title={`计划口径：${cycle.plan_source}`}>
        实际周期：实际 {cycle.actual_days} 天{endNote}，计划 {cycle.planned_days} 天，
        <span style={{ color: cycle.delta_days > 0 ? "var(--amber)" : "inherit" }}>{delta}</span>
      </li>
      <li>
        签字前改动率 {er.rate == null ? "暂无" : pct(er.rate)}
        {er.deliverables.length > 0 && `（${er.deliverables.map((d) => `${delivName(d.code, d.title)} ${pct(d.rate)}`).join("，")}；共 ${er.chapters} 章，进 B73 校准）`}
      </li>
      <li>变更单 {co.total} 份（生效 {co.effective}）</li>
    </ul>
  );
}

export default function Retro({ code, retro, summary, isManager, onDone }) {
  const [items, setItems] = useState(null);     // 预览结果：[{id, kind_name, title, text, on}]
  const [skipping, setSkipping] = useState(false);
  const [reason, setReason] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [label, cls] = STATE[retro.state] || STATE[""];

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
  const preview = () => run(async () => {
    const r = await api.retroPreview(code);
    setItems(r.items.map((i) => ({ ...i, on: true })));
  });
  const submit = () => run(async () => {
    await api.retroSubmit(code, items.filter((i) => i.on).map(({ title, text }) => ({ title, text })), note.trim());
    setItems(null);
    onDone?.();
  });
  const skip = () => run(async () => {
    await api.retroSkip(code, reason.trim());
    setSkipping(false);
    onDone?.();
  });
  const edit = (id, patch) => setItems((xs) => xs.map((x) => (x.id === id ? { ...x, ...patch } : x)));
  const chosen = items ? items.filter((i) => i.on).length : 0;

  return (
    <div className="sub" aria-label="结项复盘" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
      <div className="sb">
        <b>结项复盘</b>
        <span className={`chip ${cls}`}>{label}</span>
      </div>
      {summary && <Summary s={summary} />}
      {retro.state === "skipped" && retro.reason && <div>理由：{retro.reason}</div>}
      {retro.state === "submitted" && retro.upload_id && <div>已交知识审核，投料编号 {retro.upload_id}</div>}
      {isManager && !retro.state && (
        <>
          {!retro.can_submit && (
            <div style={{ color: "var(--amber)" }}>客户未同意去标识经验积累（或为严格档），只能选“本项目无可沉淀”。</div>
          )}
          {items && (
            <ul className="lst" aria-label="去标识候选">
              {items.length === 0 && <li>没有从签署稿和调研题改动里找到可沉淀的候选，可只写心得，或选“本项目无可沉淀”。</li>}
              {items.map((i) => (
                <li key={i.id} style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                  <label>
                    <input type="checkbox" checked={i.on} onChange={(e) => edit(i.id, { on: e.target.checked })} />
                    {" "}{i.kind_name}
                  </label>
                  <input className="inp" aria-label="候选标题" maxLength={200} value={i.title} disabled={!i.on}
                    onChange={(e) => edit(i.id, { title: e.target.value })} />
                  <textarea className="inp" aria-label="候选内容" rows={4} maxLength={4000} value={i.text}
                    disabled={!i.on} onChange={(e) => edit(i.id, { text: e.target.value })} />
                </li>
              ))}
            </ul>
          )}
          {items && !skipping && (
            <label>一两句心得（选填，不写客户名称，最多 200 字）
              <input className="inp" aria-label="一两句心得" maxLength={200} value={note}
                onChange={(e) => setNote(e.target.value)} />
            </label>
          )}
          {skipping && (
            <label>本项目无可沉淀的理由（不写客户名称，最多 200 字）
              <input className="inp" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
          )}
          {error && <div className="err" role="alert">{error}</div>}
          <div className="row">
            {retro.can_submit && !skipping && (
              <button className="btn" disabled={busy} onClick={preview}>{items ? "重新预览" : "预览去标识结果"}</button>
            )}
            {retro.can_submit && items && !skipping && (
              <button className="btnp" disabled={busy || (chosen === 0 && !note.trim())} onClick={submit}>
                提交知识中心（{chosen} 条{note.trim() ? " + 心得" : ""}，我确认已去标识）
              </button>
            )}
            {skipping ? (
              <>
                <button className="btnp" disabled={busy || !reason.trim()} onClick={skip}>确认无可沉淀</button>
                <button className="btn" disabled={busy} onClick={() => setSkipping(false)}>取消</button>
              </>
            ) : <button className="btn" disabled={busy} onClick={() => setSkipping(true)}>本项目无可沉淀</button>}
          </div>
        </>
      )}
    </div>
  );
}
