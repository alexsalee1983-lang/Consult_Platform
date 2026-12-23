// 六期 A171 驾驶舱 ⑧ 交付管理（设计基线 54-v4 PMBLK54，负责人 12-08 定）：三页签摘要（计划｜商务与付款｜风险与变更），
// 只读、不放编辑控件；计划页签只看关口预测（#2012 总成 9.2 人日全部下线：报价估算与累计人日线去掉）；“维护 →”去交付管理对应页签（计划去计划，商务和风险经变更登记）；风险页签另跳异常处理（issue 1229）。与交付管理页四页签并存。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { COCKPIT_TABS, GATE_TONE, maintainSeg, payByGate, payNodes, payments } from "../delivery.js";
import { Forecast } from "./PmLine.jsx";
import { mmdd, nodeDates } from "../cockpit/home.js";
import { Loading, LoadFail, useFails } from "./common.jsx";
import { StatusChip } from "./kit.jsx";
import RelLink from "./RelLink.jsx";

// issue 2033（60-v10 驾驶舱 › 交付管理 › 计划）：关口表——关口 | 会议 | 计划 | 预测；计划日取主计划会议里程碑，预测取关口状态
const GATE_NODE = { 1: "n1", 2: "n3", 3: "n5", "opt-n4": "n4" };
function GateTable({ rows, dates }) {
  return (
    <div className="tbl-wrap">
      <table className="tbl" aria-label="关口预测">
        <thead><tr><th>关口</th><th>会议</th><th>计划</th><th>预测</th></tr></thead>
        <tbody>{rows.map((g) => (
          <tr key={g.id}><td>{g.name.split(" · ")[0]}</td><td>{g.after} · {g.name.split(" · ")[1] || ""}{g.optional ? "（可选）" : ""}</td>
            <td className="mono">{mmdd(dates[GATE_NODE[g.id]]) || "未排期"}</td>
            <td><StatusChip tone={GATE_TONE[g.status]}>{g.status_name}</StatusChip></td></tr>))}
        </tbody>
      </table>
    </div>
  );
}

export default function DeliveryBrief({ code, depth }) {
  const [tab, setTab] = useState("plan");
  const [pm, setPm] = useState(null);
  const [intake, setIntake] = useState(null);
  const [chg, setChg] = useState(null);
  const [gates, setGates] = useState(null);
  const [tick, setTick] = useState(0);
  const { bad, load } = useFails();   // issue 1233：取数失败不再吞掉——计划取不到不再一直转圈，显示“没取到，重试”
  useEffect(() => {
    let live = true;
    load("pm", () => api.pm(code), (d) => live && setPm(d));
    load("intake", () => api.intake(code), (d) => live && setIntake(d));
    load("chg", () => api.changeOrders(code), (d) => live && setChg(d?.summary || null));
    load("gates", () => api.gates(code), (d) => live && setGates(d));   // issue 1503：付款按关口；取不到时按付款节点逐行
    return () => { live = false; };
  }, [code, tick, load]);
  const failed = ["pm", "intake", "chg"].filter((k) => bad[k]);
  const base = `/project/${encodeURIComponent(code)}`;
  const risks = (pm?.issues?.items || []).filter((x) => x.kind === "risk");
  const fin = pm?.summary?.finish || {};
  const pay = payments(intake);
  const nodes = payNodes(pay);
  const byGate = payByGate(gates);
  const amount = intake?.card?.fields?.amount?.value;
  return (
    <section className="pnl pad" aria-label="交付管理摘要">
      <div className="sb"><span className="row"><h3 className="h2">交付管理</h3><span className="u-chip c-n">只读</span></span>
        <span className="row">{tab === "risk" && <RelLink to={`${base}/exc`}>异常处理</RelLink>}<RelLink to={`${base}/${maintainSeg(tab)}`}>维护</RelLink></span></div>
      {/* issue 2033（60-v10 .mini-tabs）：卡内小页签用按钮组，不占页面页签条 */}
      <div className="row g6" aria-label="交付管理小页签">
        {COCKPIT_TABS.map(([k, n]) => (
          <button key={k} type="button" aria-pressed={tab === k} className={`u-btn sm${tab === k ? " pri" : " ghost"}`} onClick={() => setTab(k)}>{n}</button>
        ))}
      </div>
      {failed.length > 0 && <LoadFail what={failed.map((k) => ({ pm: "计划", intake: "合同要点", chg: "变更" })[k]).join("、")} onRetry={() => setTick((t) => t + 1)} />}
      {!pm ? !bad.pm && <Loading inline /> : (
        <div aria-label={COCKPIT_TABS.find(([k]) => k === tab)[1]}>
          {tab === "plan" && (
            <>
              {byGate && <GateTable rows={byGate.rows} dates={nodeDates(pm.plan, depth)} />}
              <div className="sub">第 {pm.plan.week} 周 · {pm.plan.phase}阶段 · 预计结束 {fin.predicted || "未排期"}
                {fin.planned && fin.predicted && fin.predicted > fin.planned ? `（计划 ${fin.planned}，顺延）` : ""}</div>
              <Forecast plan={pm.plan} />
              <div className="row mt6"><span className="f1" /><RelLink to={`${base}/plan`}>看计划</RelLink></div>
            </>
          )}
          {tab === "biz" && (
            <>
              <div className="tbl-wrap">
                <table className="tbl">
                <thead><tr><th>项</th><th>挂在</th><th>状态</th></tr></thead>
                <tbody>
                  <tr><td>合同金额</td><td>{amount ? `${amount} · 立项后只读` : "合同要点卡未写明"}</td><td>—</td></tr>
                  {byGate ? (
                    <>
                      {byGate.rows.map((g) => (
                        <tr key={g.id} data-gate={g.id}><td>{g.pays.length ? g.pays.join("；") : "—"}</td><td>{g.name}（{g.after}{g.optional ? "，可选" : ""}）</td>
                          <td><StatusChip tone={GATE_TONE[g.status]}>{g.status_name}</StatusChip></td></tr>
                      ))}
                      {byGate.unmapped.map((t, i) => <tr key={`u${i}`}><td>{t}</td><td>未映射到关口</td><td><StatusChip tone="warn">待映射</StatusChip></td></tr>)}
                    </>
                  ) : (
                    <>
                      {nodes.map((x, i) => <tr key={i}><td>{x.name}</td><td>{x.at}</td><td><span className="u-chip c-n">未登记到账</span></td></tr>)}
                      {!nodes.length && <tr><td>付款节点</td><td>合同要点卡未写明</td><td>—</td></tr>}
                    </>
                  )}
                </tbody>
              </table></div>
              <div className="sub">合同金额与付款节点立项后只读，只能经变更登记改；付款节点按合同映射挂到关口，映射在结项汇报会后的合同映射清单里改。</div>
            </>
          )}
          {tab === "risk" && (
            <>
              {chg?.baseline != null && <div className="sub"><span className="u-chip c-g">范围基线 v{chg.baseline}</span></div>}
              <div className="sub">变更单候选 {pm.summary.change_candidates} · 风险 {pm.summary.risks} · 问题 {pm.summary.issues}</div>
              <ul className="lst">
                {risks.map((x, i) => <li key={i}><span className="u-chip c-r">风险</span> {x.text}</li>)}
                {(pm.change_orders?.items || []).slice(0, 3).map((x) => <li key={x.id}><span className="u-chip c-c">{x.status_name}</span> {x.request}</li>)}
                {risks.length === 0 && !(pm.change_orders?.items || []).length && <li className="sub">暂无风险与变更</li>}
              </ul>
            </>
          )}
        </div>
      )}
    </section>
  );
}
