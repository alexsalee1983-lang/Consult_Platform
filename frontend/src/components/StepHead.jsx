// issue 1233（54-v4 head / RACI / notready / M.reopen）：全部工序页的横切页头，由项目布局统一挂在每个工序页最上面——
// 三态（未就绪 / 作业中 / 已完成，与左栏灯同源）、页头三格（录入 · 审阅 · 签字或客户确认，取值同团队表）、
// 未就绪显示“还不能开始”（页面照常可看，前置完成后自动切到作业中）、已完成可“重新打开”（已签署交付件回到 v+1 草稿，原因必填，只有项目经理）。
// 取数失败不吞：显示“这部分没取到，重试”。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { stepLights, stepName } from "../cockpit/navTree.js";
import { raci, reopenable, STATE_CLS, STATE_NAME, stepState, waitFor } from "../cockpit/stepHead.js";
import { notifyTodos, TODOS_EVENT } from "../cockpit/view.js";
import { LoadFail, useFails } from "./common.jsx";
import { askConfirm } from "./ConfirmDialog.jsx";

export default function StepHead({ code, seg }) {
  const { user } = useAuth();
  const [d, setD] = useState({});
  const [tick, setTick] = useState(0);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const { bad, load } = useFails();
  const step = raci(seg, []) !== null;
  useEffect(() => {
    const f = () => setTick((t) => t + 1);
    window.addEventListener(TODOS_EVENT, f);
    return () => window.removeEventListener(TODOS_EVENT, f);
  }, []);
  useEffect(() => {
    if (!step) return undefined;
    let live = true;
    const put = (k) => (v) => live && setD((o) => ({ ...o, [k]: v }));
    load("p", () => api.project(code), put("p"));
    load("pano", () => api.panorama(code), put("pano"));
    load("ms", () => api.members(code), put("ms"));
    return () => { live = false; };
  }, [code, step, tick, load]);
  const retry = useCallback(() => setTick((t) => t + 1), []);
  if (!step) return null;
  const failed = bad.p || bad.pano || bad.ms;
  const { p, pano, ms } = d;
  const r = raci(seg, ms);
  const st = p && pano ? stepState(stepLights(p, pano, [], p.depth)[seg]) : "";
  const isPm = (ms || []).some((m) => m.username === user?.username && m.project_role === "manager");
  const signed = st === "done" ? reopenable(seg, p) : [];
  const reopen = async () => {
    const why = await askConfirm({
      title: `重新打开 · ${stepName(seg, p.depth)}`,
      risk: "基于已签定稿新建 v+1 草稿，原定稿保留只读；下游已引用的交付件会收到“上游已变”提示，涉及范围的改动在重新定稿时登记变更。",
      reason: "重新打开的原因（必填）", okText: "重新打开",
    });
    if (!why) return;
    setBusy(true); setMsg("");
    try {
      for (const c of signed) await api.reopenDeliverable(code, c, why);
      setMsg("已重新打开，回到作业中（v+1 草稿）");
      notifyTodos();
    } catch (e) { setMsg(e.message || "重新打开失败"); } finally { setBusy(false); }
  };
  return (
    <>
      {failed && <LoadFail what="工序状态与分工" onRetry={retry} />}
      {(st || msg) && <div className="row g8 mb8" aria-label="工序状态">
        {st && <span className={`u-chip ${STATE_CLS[st]}`}>{STATE_NAME[st]}</span>}
        {signed.length > 0 && isPm && <button type="button" className="u-btn sm" disabled={busy} onClick={reopen}>重新打开</button>}
        {signed.length > 0 && !isPm && <span className="sub">要改先请项目经理重新打开</span>}
        {msg && <span className="sub" role="status">{msg}</span>}
      </div>}
      {ms && (
        <div className="raci" aria-label="页头三格">
          <div><span className="cap">录入</span><b className="sub">{r.input}</b></div>
          <div><span className="cap">审阅</span><b className="sub">{r.review}</b></div>
          <div><span className="cap">签字 / 客户确认</span><b className="sub">{r.sign}</b></div>
          <div className="sub">{r.note}{r.split && <><br />写签分离：签署人不能签自己写的章节，除非已经另一位项目经理复核，平台自动拦截</>}</div>
        </div>
      )}
      {st === "todo" && (
        <div className="nr" role="note" aria-label="还不能开始">
          <b>还不能开始</b> <span className="sub">等待：{waitFor(seg, p.depth)}</span>
          <div className="sub mt6">前置一完成自动切到“作业中”，责任人的“我的任务”自动出现这张卡；不需要人点。本页内容可先看。</div>
        </div>
      )}
    </>
  );
}
