import { useState } from "react";
import { api } from "../api.js";

const STATE = { submitted: ["已提交知识中心", "c-g"], skipped: ["本项目无可沉淀", "c-g"], "": ["待复盘", "c-a"] };

// 结项复盘 ④ 沉淀候选（四期 A38，方案 8.3）：两步提交——预览去标识结果（可改、可取消勾选）→ 提交知识中心；
// “本项目无可沉淀”单独按钮、须写理由。只有项目经理能操作；未同意经验积累或严格保护时只能选无可沉淀。
// issue 1339：原 Retro.jsx 下线改名；① 计划 vs 实际挪到 CloseRetro，一两句心得改为 ② 三问（RetroAnswers），
// 三问与团队补充由后端随提交一并拼进投料，所以只填了三问也能提交（hasAnswers）。
export default function RetroCandidates({ code, retro, hasAnswers, isManager, onDone }) {
  const [items, setItems] = useState(null);     // 预览结果：[{id, kind_name, title, text, on}]
  const [skipping, setSkipping] = useState(false);
  const [reason, setReason] = useState("");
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
    await api.retroSubmit(code, items.filter((i) => i.on).map(({ title, text }) => ({ title, text })));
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
    <div className="sub col g6" aria-label="沉淀候选">
      <div className="sb">
        <b>④ 沉淀候选（提交后进知识中心审核队列）</b>
        <span className={`u-chip ${cls}`}>{label}</span>
      </div>
      {retro.state === "skipped" && retro.reason && <div>理由：{retro.reason}</div>}
      {retro.state === "submitted" && retro.upload_id && <div>已交知识审核，投料编号 {retro.upload_id}</div>}
      {isManager && !retro.state && (
        <>
          {!retro.can_submit && (
            <div className="tx-amber">客户未同意去标识经验积累（或为严格保护），只能选“本项目无可沉淀”。</div>
          )}
          {items && (
            <ul className="lst" aria-label="去标识候选">
              {items.length === 0 && <li>没有从签署稿和调研题改动里找到可沉淀的候选，可只交三问，或选“本项目无可沉淀”。</li>}
              {items.map((i) => (
                <li key={i.id} className="col g4">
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
          {skipping && (
            <label>本项目无可沉淀的理由（不写客户名称，最多 200 字）
              <input className="inp" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} />
            </label>
          )}
          {error && <div className="err" role="alert">{error}</div>}
          <div className="row">
            {retro.can_submit && !skipping && (
              <button className="u-btn" disabled={busy} onClick={preview}>{items ? "重新预览" : "预览去标识结果"}</button>
            )}
            {retro.can_submit && items && !skipping && (
              <button className="u-btn pri" disabled={busy || (chosen === 0 && !hasAnswers)} onClick={submit}
                title="我确认已去标识，提交知识中心审核">
                提交（{chosen} 条{hasAnswers ? " + 三问" : ""}）
              </button>
            )}
            {skipping ? (
              <>
                <button className="u-btn pri" disabled={busy || !reason.trim()} onClick={skip}>确认无可沉淀</button>
                <button className="u-btn" disabled={busy} onClick={() => setSkipping(false)}>取消</button>
              </>
            ) : <button className="u-btn" disabled={busy} onClick={() => setSkipping(true)}>本项目无可沉淀</button>}
          </div>
        </>
      )}
    </div>
  );
}
