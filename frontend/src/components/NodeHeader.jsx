// issue 1498（工序 v2 4.1 统一页头第二行、第八节 NodeHeader；59 稿 renderNH）：每个工序页顶部的状态行，回答“现在该谁动手”——
// 色 + 形 + 文案（等前置 / Agent 起草中 / 待你处理 / 待客户 / 已定稿），按当前用户角色翻译；等前置逐项列“还缺什么”可点去补；
// “需更新”琥珀小点，点开看变了什么、来自哪里（变更说明入口）；“只看待我处理”开关写进地址 ?mine=1，页内列表据此筛。
// 纯展示：状态由 StepHead 从 /api/projects/{code}/node-states 取来传入（与左栏灯同源）。
import { useState } from "react";
import { useSearchParams } from "react-router";
import { dueInfo } from "../fmt.js";
import { STATE_LAMP, STATE_NAME, who } from "../cockpit/nodeState.js";
import RelLink from "./RelLink.jsx";
import { useModelDown } from "../modelStatus.js";

export function NodeLamp({ state, stale }) {
  return (
    <>
      <i className={`l l-${STATE_LAMP[state] || "g"}`} role="img" aria-label={STATE_NAME[state]} title={STATE_NAME[state]} />
      {stale ? <i className="l-st" role="img" aria-label="需更新" title="需更新" /> : null}
    </>
  );
}

export default function NodeHeader({ code, step, isPm = false, children }) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useSearchParams();
  const down = useModelDown();
  if (!step) return null;
  const base = `/project/${encodeURIComponent(code)}`;
  const mineOnly = q.get("mine") === "1";
  const toggleMine = () => {
    const n = new URLSearchParams(q);
    if (mineOnly) n.delete("mine"); else n.set("mine", "1");
    setQ(n, { replace: true });
  };
  const stale = step.stale || [];
  return (
    <>
      <div className={`nh2 st-${step.state}`} aria-label="该谁动手" data-state={step.state}>
        <span className="cap">该谁动手</span>
        <NodeLamp state={step.state} />
        <span className="nhs">{who(step, { isPm, down })}</span>
        {step.state === "blocked" && step.missing?.length > 0 && (
          <span className="need" aria-label="还缺什么">等前置：{step.missing.map((m) => <RelLink key={m.to} to={`${base}/${m.to}`}>{m.label}</RelLink>)}</span>
        )}
        {step.state === "client" && step.client > 0 && <span className="sub">客户还有 {step.client} 项没回</span>}
        {step.state === "drafting" && <span className="sub">{down ? "恢复后自动继续，可以先看已写好的部分" : "不用等，可以先看已写好的部分"}</span>}
        {step.mine > 0 && <span className="sub">待我处理 {step.mine} 项</span>}
        {stale.length > 0 && (
          <button type="button" className="u-btn sm stale" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
            <i className="l-st" aria-hidden="true" />需更新 {stale.length}
          </button>
        )}
        <button type="button" className="u-btn sm" aria-pressed={mineOnly} onClick={toggleMine}>只看待我处理</button>
        {children}
        {step.due && <span className={`due${dueInfo(step.due).late ? " tx-r" : ""}`}>截止 <b>{dueInfo(step.due).text}</b></span>}
      </div>
      {open && stale.length > 0 && (
        <ul className="lst mb8" aria-label="变更说明">
          {stale.map((s, i) => (
            <li key={i}><span>{s.what}</span> <span className="sub">（{s.why}）</span> <RelLink to={`${base}/${s.to}`}>看变了什么</RelLink></li>
          ))}
        </ul>
      )}
    </>
  );
}
