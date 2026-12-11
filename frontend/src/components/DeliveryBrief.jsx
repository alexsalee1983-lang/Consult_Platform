// 六期 A171 驾驶舱 ⑧ 交付管理（设计基线 54-v4 PMBLK54，负责人 12-08 定）：三页签摘要（计划与人日｜商务与付款｜风险与变更），
// 只读、不放编辑控件；“维护 →”去交付管理对应页签（计划去计划与人日，商务和风险经变更登记）；风险页签另跳异常处理（issue 1229）。与交付管理页四页签并存。
import { useEffect, useState } from "react";
import { api } from "../api.js";
import { COCKPIT_TABS, maintainSeg, payments } from "../delivery.js";
import { Forecast } from "./PmLine.jsx";
import { Loading } from "./common.jsx";
import RelLink from "./RelLink.jsx";

export default function DeliveryBrief({ code }) {
  const [tab, setTab] = useState("plan");
  const [pm, setPm] = useState(null);
  const [intake, setIntake] = useState(null);
  useEffect(() => {
    let live = true;
    api.pm(code).then((d) => live && setPm(d)).catch(() => {});
    api.intake(code).then((d) => live && setIntake(d)).catch(() => {});
    return () => { live = false; };
  }, [code]);
  const base = `/project/${encodeURIComponent(code)}`;
  const risks = (pm?.issues?.items || []).filter((x) => x.kind === "risk");
  const fin = pm?.summary?.finish || {};
  const pay = payments(intake);
  return (
    <section className="pnl pad" aria-label="交付管理摘要">
      <div className="sb"><span className="row"><b>⑧ 交付管理</b><span className="chip c-n">只读</span></span>
        <span className="row">{tab === "risk" && <RelLink to={`${base}/exc`}>异常处理</RelLink>}<RelLink to={`${base}/${maintainSeg(tab)}`}>维护</RelLink></span></div>
      <div className="tabs" role="tablist">
        {COCKPIT_TABS.map(([k, n]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} className={tab === k ? "on" : undefined} onClick={() => setTab(k)}>{n}</button>
        ))}
      </div>
      {!pm ? <Loading inline /> : (
        <div role="tabpanel">
          {tab === "plan" && (
            <>
              <div className="sub">第 {pm.plan.week} 周 · {pm.plan.phase}阶段 · 预计结束 {fin.predicted || "未排期"}
                {fin.planned && fin.predicted && fin.predicted > fin.planned ? `（计划 ${fin.planned}，顺延）` : ""}</div>
              <Forecast plan={pm.plan} />
            </>
          )}
          {tab === "biz" && (
            <>
              <div className="tbl-wrap">
                <table className="tbl">
                <thead><tr><th>项</th><th>内容</th><th>状态</th></tr></thead>
                <tbody>
                  <tr><td>付款节点</td><td>{pay || "合同要点卡未写明"}</td><td><span className="chip c-n">只读</span></td></tr>
                </tbody>
              </table></div>
              <div className="sub">合同金额与付款节点立项后只读，只能经变更登记改。</div>
            </>
          )}
          {tab === "risk" && (
            <>
              <div className="sub">变更单候选 {pm.summary.change_candidates} · 风险 {pm.summary.risks} · 问题 {pm.summary.issues}</div>
              <ul className="lst">
                {risks.map((x, i) => <li key={i}><span className="chip c-r">风险</span> {x.text}</li>)}
                {(pm.change_orders?.items || []).slice(0, 3).map((x) => <li key={x.id}><span className="chip c-c">{x.status_name}</span> {x.request}</li>)}
                {risks.length === 0 && !(pm.change_orders?.items || []).length && <li className="sub">暂无风险与变更</li>}
              </ul>
            </>
          )}
        </div>
      )}
    </section>
  );
}
