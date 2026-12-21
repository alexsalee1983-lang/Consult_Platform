// issue 1233（54-v4 head / RACI / notready / M.reopen）：全部工序页的横切页头，由项目布局统一挂在每个工序页最上面——
// 页头三格（录入 · 审阅 · 签字或客户确认，取值同团队表）、已完成可“重新打开”（已签署交付件回到 v+1 草稿，原因必填，只有项目经理）。
// issue 1498：旧三态（未就绪 / 作业中 / 已完成）与“还不能开始”换成三格上方的 NodeHeader 5 态状态行（node-states，与左栏灯同源）。
// 取数失败不吞：显示“这部分没取到，重试”。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { useAuth } from "../auth.jsx";
import { stepName } from "../cockpit/navTree.js";
import { stepOf } from "../cockpit/nodeState.js";
import { raci, reopenable } from "../cockpit/stepHead.js";
import { notifyTodos, TODOS_EVENT } from "../cockpit/view.js";
import { LoadFail, useFails } from "./common.jsx";
import { askConfirm } from "./ConfirmDialog.jsx";
import NodeHeader from "./NodeHeader.jsx";
import PageTodo from "./PageTodo.jsx";

export default function StepHead({ code, seg }) {
  const { user } = useAuth();
  const [d, setD] = useState({});
  const [tick, setTick] = useState(0);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [gone, setGone] = useState(false);   // issue 1952：项目 404 时页头整块不显示，只留页面的统一 404 出口
  const { bad, load } = useFails();
  const isStep = raci(seg, []) !== null;
  useEffect(() => {
    const f = () => setTick((t) => t + 1);
    window.addEventListener(TODOS_EVENT, f);
    return () => window.removeEventListener(TODOS_EVENT, f);
  }, []);
  useEffect(() => {
    if (!isStep) return undefined;
    let live = true;
    const put = (k) => (v) => live && setD((o) => ({ ...o, [k]: v }));
    load("p", () => api.project(code).catch((e) => { if (e?.status === 404 && live) setGone(true); throw e; }), put("p"));
    load("ns", () => api.nodeStates(code), put("ns"));
    load("ms", () => api.members(code), put("ms"));
    return () => { live = false; };
  }, [code, isStep, tick, load]);
  useEffect(() => { setGone(false); }, [code]);   // issue 1957：切项目时重置 404 状态
  const retry = useCallback(() => setTick((t) => t + 1), []);
  if (!isStep || gone) return null;
  const failed = bad.p || bad.ns || bad.ms;
  const { p, ns, ms } = d;
  const r = raci(seg, ms);
  const step = stepOf(ns, seg);
  const st = step?.state || "";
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
      {step && ms && (
        <NodeHeader code={code} step={step} isPm={isPm}>
          {signed.length > 0 && isPm && <button type="button" className="u-btn sm" disabled={busy} onClick={reopen}>重新打开</button>}
          {signed.length > 0 && !isPm && <span className="sub">要改先请项目经理重新打开</span>}
        </NodeHeader>
      )}
      {msg && <div className="sub mb8" role="status">{msg}</div>}
      <PageTodo code={code} seg={seg} />{/* 六期 A247（总成 2.10）：第二层“待你处理”，与左栏本段角标同数 */}
      {ms && (
        <div className="raci" aria-label="页头三格">
          <div><span className="cap">录入</span><b className="sub">{r.input}</b></div>
          <div><span className="cap">审阅</span><b className="sub">{r.review}</b></div>
          <div><span className="cap">签字 / 客户确认</span><b className="sub">{r.sign}</b></div>
          <div className="sub">{r.note}{r.split && <><br />写签分离：签署人不能签自己写的章节，除非已经另一位项目经理复核，平台自动拦截</>}</div>
        </div>
      )}
    </>
  );
}
