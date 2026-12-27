// issue 1229（54-v4 MD.change）：“记为变更”就地登记，不再跳页——任何页面点“记为变更”填一张小表，进变更登记册待项目经理判定。
// 只登记，不判定；内容先过后端机密级检测。ChangeDialog = 抽屉包一层，给没有现成抽屉的页面用。
// 六期去人日：影响只填工期（天，可负）与交付件增减（多项用顿号或逗号隔开）。
import { useState } from "react";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import Drawer from "./Drawer.jsx";
import { DraftNotice, useDraft, useTierPersist } from "./useDraft.jsx";   // issue 2289 本地草稿

export const CHANGE_KINDS = [["scope", "范围"], ["time", "时间"], ["deliverable", "交付件"],
  ["extra", "客户额外需求"], ["staff", "人员"]];
export const list = (t) => t.split(/[、，,；;\n]+/).map((x) => x.trim()).filter(Boolean);

// init：调用方预填（issue 1273 自定义方案初评超范围时带变更说明、类型、工期、超合同），提交前仍可改。
export function ChangeForm({ code, origin, onDone, onCancel, init }) {
  const [kind, setKind] = useState(init?.kind || "scope");
  const [text, setText] = useState(init?.request || "");
  const [dur, setDur] = useState(init?.duration_days ? String(init.duration_days) : "");
  const [add, setAdd] = useState("");
  const [remove, setRemove] = useState("");
  const [over, setOver] = useState(!!init?.commercial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [base] = useState(() => ({ kind: init?.kind || "scope", text: init?.request || "",
    dur: init?.duration_days ? String(init.duration_days) : "", add: "", remove: "", over: !!init?.commercial }));
  const draft = useDraft(`change:${code}:${origin}`, { kind, text, dur, add, remove, over }, base, useTierPersist(code));
  const restore = (v) => { setKind(v.kind); setText(v.text); setDur(v.dur); setAdd(v.add); setRemove(v.remove); setOver(v.over); };
  async function submit() {
    setBusy(true);
    setError("");
    try {
      const o = await api.registerChange(code, { request: text.trim(), kind, origin,
        duration_days: dur === "" ? null : Math.round(Number(dur)), deliverables_add: list(add),
        deliverables_remove: list(remove), commercial: over });
      restore(base);   // 回到初始值，表单留在页上时不再把已提交的内容当草稿存回去
      draft.clear();
      notifyTodos();
      onDone?.(`已记为变更 ${o.reg_code}，进变更登记册待项目经理判定`);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form className="col g6" aria-label="记为变更" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <div className="sub">范围、时间、交付件的改动都从这里进变更登记册，项目经理判定；超出合同的出变更单给客户签。</div>
      <div className="sub">来源：{origin}</div>
      <DraftNotice draft={draft.pending} what="变更说明" onRestore={() => restore(draft.pending.value)} onDiscard={draft.clear} />
      <div className="row wrap g6" role="group" aria-label="类型">
        {CHANGE_KINDS.map(([k, n]) => (
          <button key={k} type="button" className="u-btn sm" aria-pressed={kind === k} onClick={() => setKind(k)}>{n}</button>))}
      </div>
      <textarea aria-label="变更说明" rows={3} value={text} onChange={(e) => setText(e.target.value)}
        placeholder="一句话写清客户要什么（不写口令、IP、人名）" />
      <div className="row wrap g6">
        <label className="field">工期影响（天）<input type="number" step="1" aria-label="工期影响" value={dur} onChange={(e) => setDur(e.target.value)} /></label>
        <label className="field">新增交付件<input aria-label="新增交付件" value={add} onChange={(e) => setAdd(e.target.value)} placeholder="名称，多项用顿号隔开" /></label>
        <label className="field">去掉的交付件<input aria-label="去掉的交付件" value={remove} onChange={(e) => setRemove(e.target.value)} placeholder="代号或名称" /></label>
      </div>
      <label className="row g6"><input type="checkbox" checked={over} onChange={(e) => setOver(e.target.checked)} />超出合同：需客户签变更单</label>
      {error && <div className="sub err" role="alert">{error}</div>}
      <div className="row g6">
        <button type="submit" className="u-btn pri" disabled={busy || !text.trim()}>提交项目经理审批</button>
        {onCancel && <button type="button" className="u-btn sm" onClick={() => { draft.clear(); onCancel(); }}>取消</button>}
      </div>
    </form>
  );
}

export default function ChangeDialog({ code, origin, onClose, onDone }) {
  return (
    <Drawer title="记为变更" onClose={onClose}>
      <ChangeForm code={code} origin={origin} onCancel={onClose} onDone={(m) => { onDone?.(m); onClose(); }} />
    </Drawer>
  );
}
