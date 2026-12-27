// 六期 工序 v2 4.6（issue 1502）：关口页公共组件——清单 + 放行按钮（立项项目全景、各会后关口共用）。
// A248（总成 2.12 ②）：已放行后条件被推翻（如范围变更纳入待补签）显示“条件被推翻”，放行记录保留。
// 每项“已满足 / 未满足（去处理 →）”，全部满足且当前用户可放行（后端 allowed_actions 含 release）才能点“放行”。
// issue 1801：readonly 只看条件不给放行按钮（驾驶舱关口卡“看条件”弹框用）。
// issue 2034：okText 放行按钮文字（会后关口用 60-v10 的“通过关口 ①”），缺省“放行”。
import { useState } from "react";
import { gateReady } from "../gate0.js";
import { fmtTime } from "../localDate.js";
import { StatusChip } from "./kit.jsx";
import RelLink from "./RelLink.jsx";

export default function GateChecklist({ code, title = "关口清单", checks, canRelease = false, blockedReason = "", released, onRelease, readonly = false, okText = "放行" }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const ready = gateReady(checks);
  const base = `/project/${encodeURIComponent(code)}`;
  const go = async () => {
    setBusy(true); setMsg("");
    try { await onRelease(); } catch (e) { setMsg(e.detail?.message || e.message || "放行失败"); } finally { setBusy(false); }
  };
  return (
    <section className="pnl pad mb8" aria-label={title}>
      <div className="sb"><h3 className="cap">{title}</h3>
        {released ? <StatusChip tone={ready ? "ok" : "warn"}>{ready ? "已放行" : "已放行 · 条件被推翻，需更新"}</StatusChip> : <StatusChip tone={ready ? "ok" : "warn"}>{ready ? "可放行" : "未满足"}</StatusChip>}
      </div>
      <ul className="lst mt8">
        {(checks || []).map((c) => (
          <li key={c.key} data-check={c.key} data-met={c.met ? "1" : "0"}>
            <StatusChip tone={c.met ? "ok" : "danger"}>{c.met ? "已满足" : "未满足"}</StatusChip> <b>{c.label}</b>
            <div className="sub">{c.detail}{!c.met && c.to && <> · <RelLink to={`${base}/${c.to}`}>{`${c.to_label || "去处理"} →`}</RelLink></>}</div>
          </li>
        ))}
      </ul>
      {readonly ? null : released ? (
        <div className="sub mt8">{released.by} 于 {fmtTime(released.at)} 放行</div>
      ) : (
        <button type="button" className="u-btn pri mt8" disabled={busy || !ready || !canRelease}
          title={!ready ? "清单全部满足才能放行" : (!canRelease ? blockedReason || "只有本项目的项目经理能放行" : "")} onClick={go}>{okText}</button>
      )}
      {msg && <div className="sub mt8" role="alert">{msg}</div>}
    </section>
  );
}
