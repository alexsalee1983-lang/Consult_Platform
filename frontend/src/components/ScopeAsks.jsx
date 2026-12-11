// 六期 去老代码⑥（issue 924）：交付管理 › 变更 顶部——待你确认的客户要求（定制项）与变更单。
// 原在四期需求页（已删，启动会 › 会议 改为会议四页签）；变更登记册（A125）上线后由它接替变更单这一块。只放人要做的事。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { blockedReason, can } from "../allowed.js";
import { notifyTodos } from "../cockpit/view.js";
import { delivName } from "../delivNames.js";
import { LoadFail, Loading, useFails } from "./common.jsx";
import { EmptyState } from "./kit.jsx";
import ClientFileBench from "./ClientFileBench.jsx";

const WAITING = ["proposed", "pending_pm"];
const OPEN = ["draft", "agreement"];

export default function ScopeAsks({ code }) {
  const [cust, setCust] = useState(null);
  const [orders, setOrders] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const { bad, load: track } = useFails();
  const load = useCallback(() => {
    track("cust", api.customizations(code), (d) => setCust(d.items || []));
    track("orders", api.changeOrders(code), (d) => setOrders(d.items || []));
  }, [code, track]);
  useEffect(load, [load]);
  const run = (fn) => {
    setBusy(true);
    setMsg("");
    fn().then(() => { load(); notifyTodos(); }).catch((e) => setMsg(e.message)).finally(() => setBusy(false));
  };
  const waiting = (cust || []).filter((i) => WAITING.includes(i.status) && !i.superseded);
  const decide = (o, d) => run(() => api.decideChangeOrder(code, o.id, d));
  return (
    <div className="rq-cols mb12">
      <section className="pnl pad" aria-label="待你确认">
        <h3 className="rq-h">待你确认 <span className="chip c-a">{waiting.length}</span></h3>
        {bad.cust ? <LoadFail what="客户要求" onRetry={load} /> : !cust ? <Loading /> : waiting.length ? waiting.map((i) => (
          <div key={i.id} className="rq-item rq-ask">
            <span>{i.text}</span>
            <span className="sub">{i.status_name} · 来自 {i.source_name}{i.deliverable ? ` · ${delivName(i.deliverable)}` : ""}</span>
            {i.card_id && <div className="row">
              <button className="btnp" disabled={busy} onClick={() => run(() => api.resolve(i.card_id, { choice: "A" }))}>确认</button>
              <button className="btn sm" disabled={busy} onClick={() => run(() => api.resolve(i.card_id, { choice: "B" }))}>不采纳</button>
            </div>}
          </div>
        )) : <EmptyState title="没有待你确认的">客户在会上、对话或改稿时提出的要求，确认后才生效。</EmptyState>}
      </section>
      <section className="pnl pad" aria-label="变更单">
        <h3 className="rq-h">变更单 <span className="chip c-n">{orders?.length ?? 0}</span></h3>
        {msg && <div className="sub" role="status">{msg}</div>}
        {bad.orders ? <LoadFail what="变更单" onRetry={load} /> : !orders ? <Loading /> : orders.length ? orders.map((o, i) => {
          const act = o.status === "draft" ? "confirm" : "agreement_signed";
          return (
            <div key={o.id} className="rq-item"><span>{o.request}</span>
              <span className="sub">影响 {(o.affects || []).map((x) => delivName(x)).join("、") || "待定"}{o.schedule ? ` · ${o.schedule}` : ""} · <span className={`chip ${o.status === "effective" ? "c-g" : o.status === "rejected" ? "c-n" : "c-a"}`}>{o.status_name}</span></span>
              {OPEN.includes(o.status) && (can(o, act)
                ? <div className="row">
                  {o.status === "draft" && <button className="btnp" disabled={busy} onClick={() => decide(o, "confirm")}>确认</button>}
                  {o.status === "draft" && <button className="btn sm" disabled={busy} onClick={() => decide(o, "reject")}>驳回</button>}
                  {o.status === "agreement" && <button className="btn sm" disabled={busy} onClick={() => decide(o, "agreement_signed")}>补充协议已签</button>}
                </div>
                : <span className="sub" role="note">待项目经理确认 · {blockedReason(o, act)}</span>)}
              {o.verdict === "formal" && ["agreement", "effective"].includes(o.status) && (
                <ClientFileBench code={code} kind="change_order" title={o.code ? `变更单 ${o.code}` : `变更单（第 ${i + 1} 份）`} fileRef={o.id}
                  onExport={() => api.exportChangeOrder(code, o.id)} />
              )}
            </div>
          );
        }) : <EmptyState title="没有变更单">超出合同范围的要求会起草变更单，由项目经理确认。</EmptyState>}
      </section>
    </div>
  );
}
