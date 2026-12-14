// 六期 去老代码⑥（issue 924）：交付管理 › 变更 顶部——待你确认的客户要求（定制项）与变更单。
// 原在四期需求页（已删，启动会 › 会议 改为会议四页签）；变更单已并入变更登记册（issue 1229，ChangeRegister.jsx）。只放人要做的事。
import { useCallback, useEffect, useState } from "react";
import { api } from "../api.js";
import { notifyTodos } from "../cockpit/view.js";
import { delivName } from "../delivNames.js";
import { LoadFail, Loading, useFails } from "./common.jsx";
import { EmptyState } from "./kit.jsx";

const WAITING = ["proposed", "pending_pm"];

export default function ScopeAsks({ code }) {
  const [cust, setCust] = useState(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const { bad, load: track } = useFails();
  const load = useCallback(() => {
    track("cust", () => api.customizations(code), (d) => setCust(d.items || []));
  }, [code, track]);
  useEffect(load, [load]);
  const run = (fn) => {
    setBusy(true);
    setMsg("");
    fn().then(() => { load(); notifyTodos(); }).catch((e) => setMsg(e.message)).finally(() => setBusy(false));
  };
  const waiting = (cust || []).filter((i) => WAITING.includes(i.status) && !i.superseded);
  return (
    <div className="mb12">
      <section className="pnl pad" aria-label="待你确认">
        <h3 className="rq-h">待你确认 <span className="u-chip c-a">{waiting.length}</span></h3>
        {msg && <div className="sub" role="status">{msg}</div>}
        {bad.cust ? <LoadFail what="客户要求" onRetry={load} /> : !cust ? <Loading /> : waiting.length ? waiting.map((i) => (
          <div key={i.id} className="rq-item rq-ask">
            <span>{i.text}</span>
            <span className="sub">{i.status_name} · 来自 {i.source_name}{i.deliverable ? ` · ${delivName(i.deliverable)}` : ""}</span>
            {i.card_id && <div className="row">
              <button className="u-btn pri" disabled={busy} onClick={() => run(() => api.resolve(i.card_id, { choice: "A" }))}>确认</button>
              <button className="u-btn sm" disabled={busy} onClick={() => run(() => api.resolve(i.card_id, { choice: "B" }))}>不采纳</button>
            </div>}
          </div>
        )) : <EmptyState title="没有待你确认的">客户在会上、对话或改稿时提出的要求，确认后才生效。</EmptyState>}
      </section>
    </div>
  );
}
