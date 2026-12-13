// issue 1229（54-v4 MD.change）：“记为变更”就地登记，不再跳页——任何页面点“记为变更”填一张小表，进变更登记册待项目经理判定。
// 只登记，不判定；内容先过后端机密级检测。ChangeDialog = 抽屉包一层，给没有现成抽屉的页面用。
import { useState } from "react";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import Drawer from "./Drawer.jsx";

export const CHANGE_KINDS = [["scope", "范围"], ["days", "人日"], ["time", "时间"], ["deliverable", "交付件"],
  ["extra", "客户额外需求"], ["staff", "人员"]];

export function ChangeForm({ code, origin, onDone, onCancel }) {
  const [kind, setKind] = useState("scope");
  const [text, setText] = useState("");
  const [days, setDays] = useState("");
  const [weeks, setWeeks] = useState("");
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit() {
    setBusy(true);
    setError("");
    try {
      const o = await api.registerChange(code, { request: text.trim(), kind, origin,
        days: days === "" ? null : Number(days), weeks: weeks === "" ? null : Number(weeks), commercial: over });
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
      <div className="sub">范围、人日、时间、交付件的改动都从这里进变更登记册，项目经理判定；超出合同的出变更单给客户签。</div>
      <div className="sub">来源：{origin}</div>
      <div className="row wrap g6" role="group" aria-label="类型">
        {CHANGE_KINDS.map(([k, n]) => (
          <button key={k} type="button" className="u-btn sm" aria-pressed={kind === k} onClick={() => setKind(k)}>{n}</button>))}
      </div>
      <textarea aria-label="变更说明" rows={3} value={text} onChange={(e) => setText(e.target.value)}
        placeholder="一句话写清客户要什么（不写口令、IP、人名）" />
      <div className="row wrap g6">
        <label className="field">人日影响<input type="number" step="0.5" aria-label="人日影响" value={days} onChange={(e) => setDays(e.target.value)} /></label>
        <label className="field">工期影响（周）<input type="number" min="0" aria-label="工期影响" value={weeks} onChange={(e) => setWeeks(e.target.value)} /></label>
      </div>
      <label className="row g6"><input type="checkbox" checked={over} onChange={(e) => setOver(e.target.checked)} />超出合同：需客户签变更单</label>
      {error && <div className="sub err" role="alert">{error}</div>}
      <div className="row g6">
        <button type="submit" className="u-btn pri" disabled={busy || !text.trim()}>提交项目经理审批</button>
        {onCancel && <button type="button" className="u-btn sm" onClick={onCancel}>取消</button>}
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
