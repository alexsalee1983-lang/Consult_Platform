// 六期 A129：方案评审 › 方案与制度（54-v4 n4-plan）。三个页签 目标方案 | 路线图 | 制度包，?tab= 定页签；
// 目标方案页签顶部是关键方向条（点开抽屉看客户约束与候选），下面是目标方案与路线图工作页（A115，取舍结果、需更新在其中列出）。
// 路线图页签：A245 表格编辑 + 甘特预览 + 程序排程，下接 A115 工作页（待你处理、导出）；制度包页签是 A116 制度包清单（#1196 接上 policy-pack 接口），逐份正文仍进 D6 交付件页。
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { ProjectLoading } from "../components/common.jsx";
import DirectionBar from "../components/DirectionBar.jsx";
import PlanRoadmap from "../components/PlanRoadmap.jsx";
import PolicyPack from "../components/PolicyPack.jsx";
import RoadmapTable from "../components/RoadmapTable.jsx";
import Tradeoffs from "../components/Tradeoffs.jsx";
import { PLAN_TABS, planTab } from "../directions.js";
import { Crumb, Tabs } from "./Delivery.jsx";
import { head, useProject } from "./ProjectPages.jsx";
import { delivTo, pageTitle } from "../cockpit/navTree.js";
import { api } from "../api.js";
import { PackReview } from "../components/V10Tail.jsx";

const base = (code) => `/project/${encodeURIComponent(code)}`;

export function PlanPolicyPage({ code }) {
  const [params] = useSearchParams();
  const tab = planTab(params.get("tab"));
  const { p, error, load } = useProject(code);
  const [tick, setTick] = useState(0);
  return (
    <>
      <Crumb code={code} name="方案评审 › 方案与制度" />
      <Tabs label="方案与制度页签" items={PLAN_TABS} on={tab} to={(k) => `${base(code)}/n4-plan?tab=${k}`} />
      {!p ? <ProjectLoading code={code} error={error} onRetry={load} /> : (
        <>
          {head(p, pageTitle("n4-plan", p.depth))}{/* issue 2035：页头用 60-v10 页名“方案材料” */}
          {tab === "plan" && (
            <>
              <DirectionBar code={p.code} onChanged={() => setTick((t) => t + 1)} />
              {/* 六期 #1180：方案取舍（问答型，Agent 出题、逐题选定）从四期分析页搬来 */}
              {/* issue 2035（60-v10 p59-plan-pack）：甘特预览 + 取舍决策卡 + 路线图表格 + 审阅右栏同页 */}
              <Tradeoffs code={p.code} qaTo={(id) => `${base(p.code)}/n4-plan?part=slides&tab=qa&card=${encodeURIComponent(id)}`} />
              <RoadmapTable code={p.code} onSaved={() => setTick((t) => t + 1)} />
              <div className="sb mb8">
                <span className="sub">先定关键方向，再分域细化目标方案；取舍结果带入目标方案与路线图。</span>
                <Link className="u-btn pri" to={delivTo(p.code, "D5")}>去目标方案工作台</Link>
              </div>
              <PlanRoadmap code={p.code} tick={tick} />
              <PackReview p={p} dcode="D5" title="方案材料" onExport={() => api.exportPlanWord(p.code)} />
            </>
          )}
          {tab === "road" && (
            <>
              <div className="sb mb8">
                <span className="sub">路线图任务挂到方案域；方向改选后受影响的任务在工作页“待你处理”里列出。</span>
                <Link className="u-btn pri" to={delivTo(p.code, "D7")}>去路线图工作台</Link>
              </div>
              {/* 六期 A245：表格编辑 + 甘特预览 + 程序排程（总成 5.14.3） */}
              <RoadmapTable code={p.code} onSaved={() => setTick((t) => t + 1)} />
              <PlanRoadmap code={p.code} tick={tick} />
            </>
          )}
          {tab === "policy" && (
            <PolicyPack code={p.code} />
          )}
        </>
      )}
    </>
  );
}
