// issue 1999（60-v10 我的任务）：列表上不再放“去处理 / 退回”，退回（交 Agent 重写）移进处理页——
// 从任务卡进来的处理页在来源回跳条里放它（FromBack），抽检抽屉里也放它。口径同原列表：意见必填、勿写客户原文。
import { useState } from "react";
import { api } from "../api.js";

export default function TaskReturn({ kind, refId, onDone }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const submit = async () => {
    setBusy(true);
    setErr("");
    try {
      await api.returnTask(kind, refId, reason.trim());
      onDone();
    } catch (e) {
      setErr(e.message);
      setBusy(false);
    }
  };
  return (
    <span className="row g6 wrap" aria-label="退回">
      {!open ? <button type="button" className="u-btn sm" onClick={() => setOpen(true)}>退回</button> : <>
        <input aria-label="退回意见" className="inp f1" maxLength={200} placeholder="退回意见（交 Agent 重写，勿写客户原文）"
          value={reason} onChange={(e) => setReason(e.target.value)} />
        <button type="button" className="u-btn pri sm" disabled={busy || !reason.trim()} onClick={submit}>确认退回</button>
      </>}
      {err && <span className="err" role="alert">{err}</span>}
    </span>
  );
}
