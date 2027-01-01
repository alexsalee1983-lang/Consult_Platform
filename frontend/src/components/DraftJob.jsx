// issue 2476（总成附录 C 各工序页“让 Agent 起草”；2.10 动词通则：让 Agent 起草 → 后台任务，产出写草稿）。
// 依据齐前置沿用 issue 1898 的 useDraftBasis：不齐置灰、悬停写缺什么、旁边“去补齐”；后端同一口径再拦一次（409）。
// 点了排后台任务，状态行显示“起草中 / 等模型恢复”，完成后回调 onDone 刷新草稿。只在任务进行中轮询状态（间隔 5 秒）。
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { AgentButton } from "./ModelDown.jsx";
import { useDraftBasis } from "./draftBasis.js";

export const POLL_MS = 5000;
const ACTIVE = ["queued", "running"];

export function draftNote(st) {
  if (!st?.status) return "";
  if (st.waiting_model) return "模型暂不可用，起草已排队，恢复后自动继续";
  if (ACTIVE.includes(st.status)) return "Agent 起草中，完成后写成草稿新版本";
  if (st.status === "failed") return `Agent 起草没完成：${st.error || "请稍后重试或手写"}`;
  return "";
}

export default function DraftJobButton({ code, dcode, seq = null, onDone, label = "让 Agent 起草本章" }) {
  const basis = useDraftBasis(code, dcode);
  const [st, setSt] = useState(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const prev = useRef("");
  const done = useRef(onDone);
  done.current = onDone;
  const refresh = useCallback(() => api.draftJobState(code, dcode).then((r) => {
    if (ACTIVE.includes(prev.current) && r.status === "done") done.current?.();
    prev.current = r.status;
    setSt(r);
  }).catch(() => {}), [code, dcode]);   // 可忽略：状态取不到只是不显示状态行，不影响起草
  useEffect(() => { prev.current = ""; setSt(null); refresh(); }, [refresh]);
  const running = ACTIVE.includes(st?.status) && (seq === null || !st.seqs?.length || st.seqs.includes(seq));
  const active = ACTIVE.includes(st?.status);
  useEffect(() => {
    if (!active) return undefined;
    const t = setTimeout(refresh, POLL_MS);
    return () => clearTimeout(t);
  }, [active, st, refresh]);

  async function start() {
    setBusy(true);
    setError("");
    try {
      const r = await api.draftJobStart(code, dcode, seq);
      prev.current = r.status;
      setSt(r);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const note = running ? draftNote(st) : st?.status === "failed" ? draftNote(st) : "";
  return (
    <>
      <AgentButton className="u-btn sm" basis={basis} disabled={busy || active} onClick={start}
        title="排后台任务，完成后写成草稿新版本，由你比对后定稿">{running ? "起草中…" : label}</AgentButton>
      {note && <span className={st?.status === "failed" ? "note-amber" : "sub"} role="status">{note}</span>}
      {error && <span className="err" role="alert">{error}</span>}
    </>
  );
}
