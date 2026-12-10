// 六期 A129：方案评审 › 方案与制度（54-v4 n4-plan）。三个页签 目标方案 | 路线图 | 制度包，?tab= 定页签；
// 目标方案页签顶部是关键方向条（点开抽屉看客户约束与候选），下面是目标方案与路线图工作页（A115，取舍结果、需更新在其中列出）。
// 路线图页签复用 A115 甘特；制度包逐份工作台随 A116 前端上线，先进交付件页。
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { ProjectLoading } from "../components/common.jsx";
import DirectionBar from "../components/DirectionBar.jsx";
import PlanRoadmap from "../components/PlanRoadmap.jsx";
import Tradeoffs from "../components/Tradeoffs.jsx";
import { PLAN_TABS, planTab } from "../directions.js";
import { Crumb, Tabs } from "./Delivery.jsx";
import { head, useProject } from "./ProjectPages.jsx";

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
          {head(p, "方案与制度")}
          {tab === "plan" && (
            <>
              <DirectionBar code={p.code} onChanged={() => setTick((t) => t + 1)} />
              {/* 六期 #1180：方案取舍（问答型，Agent 出题、逐题选定）从四期分析页搬来 */}
              <Tradeoffs code={p.code} />
              <div className="sb mb8">
                <span className="sub">先定关键方向，再分域细化目标方案；取舍结果带入目标方案与路线图。</span>
                <Link className="btnp" to={`${base(p.code)}/deliverables/D5`}>去目标方案工作台</Link>
              </div>
              <PlanRoadmap code={p.code} tick={tick} />
            </>
          )}
          {tab === "road" && (
            <>
              <div className="sb mb8">
                <span className="sub">路线图任务挂到方案域；方向改选后受影响的任务在工作页“待你处理”里列出。</span>
                <Link className="btnp" to={`${base(p.code)}/deliverables/D7`}>去路线图工作台</Link>
              </div>
              <PlanRoadmap code={p.code} tick={tick} />
            </>
          )}
          {tab === "policy" && (
            <div className="pnl pad sb">
              <span className="sub">制度包每份制度一个工作台，批注合并在制度内；方案取舍后确认清单。</span>
              <Link className="btnp" to={`${base(p.code)}/deliverables/D6`}>去制度包</Link>
            </div>
          )}
        </>
      )}
    </>
  );
}
