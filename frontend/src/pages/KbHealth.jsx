import { useCallback, useState } from "react";
import { Navigate, useSearchParams } from "react-router";
import { hasRole, isKnowledge, useAuth } from "../auth.jsx";
import { PageHeader } from "../components/kit.jsx";
import KbHealthOverview, { ComboChip } from "./KbHealthOverview.jsx";
import { MonthPlan, RevisionMonthly } from "./KbHealthPlan.jsx";
import TimePoint from "../components/TimePoint.jsx";
import KbPending from "../components/KbPending.jsx";

// 五期 A52 知识健康（知识中心改版方案 v3.1 第三节）：原“知识地图与健康”“就绪度看板”“知识使用统计”合成一页，
// 所有业务角色只读；逐条明细（贡献者、待复审、反馈条目、专家校准、使用统计）只给知识专家、知识管理员。
// 五期 A64：就绪度是主视图（默认页，缺格标出在等什么），覆盖与缺口是下钻明细。
// 六期 A64（含 A98，知识健康口径 v3.3）：只有一个口径 B70 对账——首页是健康总览（KbHealthOverview），
// 取消“覆盖与缺口”页签、就绪度并入可写率。
// K3（#1228，54-v4 health）：页名“健康总览”；月度计划、回流学习汇总、规则卡计数三块 54 没有，从本页拿掉
// （卡在“我的任务”处理）。A191（全面优化方案第五节 #9）：月度计划（KbHealthPlan.jsx）作为页签接回，只给能处理的角色
// （知识专家、知识管理员、业务负责人）；KbRuleCards.jsx 零引用已删除。
// #2073（#2010 第 1 项拍板 A，按 60-v10）：月度计划页签放开为所有登录用户只读；调优先级仍只给知识管理员（后端 can_adjust）。
// 六期 A141：库存统计（KbMap）、使用与反馈（KbUsage）两个页签由知识全景（/kb/panorama）替代，旧 ?tab=stock / usage 跳过去。
export const HEALTH_TABS = [
  { id: "ready", label: "总览" },
  { id: "plan", label: "月度计划" },
];
const MOVED = ["stock", "usage"];
// #2590 AC-v102-06：切页签只改 tab，产品 × 行业 × 地域组合留在地址里
const tabParams = (params, id) => { const n = new URLSearchParams(params); if (id === "ready") n.delete("tab"); else n.set("tab", id); return n; };

export default function KbHealth() {
  const { user } = useAuth();
  const knowledge = isKnowledge(user);
  const [params, setParams] = useSearchParams();
  const fill = knowledge || hasRole(user, "project_lead");
  const tabs = HEALTH_TABS;
  const [head, setHead] = useState(null);   // issue 2617：页头组合芯片用总览取到的组合与可选项（切月度计划页签时保留上一次）
  const q = Object.fromEntries(["industry", "region", "product"].filter((k) => params.get(k)).map((k) => [k, params.get(k)]));
  const setCombo = useCallback((k, v) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v); else next.delete(k);
    setParams(next, { replace: true });
  }, [params, setParams]);
  const tab = tabs.find((t) => t.id === params.get("tab"))?.id || "ready";
  if (MOVED.includes(params.get("tab"))) return <Navigate to="/kb/panorama" replace />;
  // 六期 A138（54-v4 F01/F02）：旧待挂载池入口 ?pool=1 改道到缺口与补齐的“待挂载池”类别
  if (params.get("pool")) return <Navigate to="/kb/gaps?kind=pool" replace />;
  return (
    <>
      {/* issue 2617（v10.2 页头）：知识中心 · 能不能写；右上组合芯片 产品 × 行业 × 地域 */}
      <PageHeader cap="知识中心 · 能不能写" title="健康总览">
        {head && <ComboChip d={head} q={q} set={setCombo} lead={hasRole(user, "project_lead")} />}
      </PageHeader>
      {head && <div className="row g8 wrap sub mb8" aria-label="状态条"><TimePoint className="u-chip c" />
        <span>规则集 {head.rules_version}{head.updated_at ? ` · 快照 ${head.updated_at}` : ""}
          {head.focus?.counts ? ` · 未补缺口 ${(head.focus.counts.person || 0) + (head.focus.counts.agent || 0) + (head.focus.counts.feed || 0)}` : ""}</span></div>}
      <KbPending page="health" />
      <div className="cap">进展汇总 · 只读</div>
      {tabs.length > 1 && <div className="u-tabs" role="tablist" aria-label="健康总览分页">
        {tabs.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} className={tab === t.id ? "on" : undefined}
            onClick={() => setParams(tabParams(params, t.id))}>{t.label}</button>
        ))}
      </div>}
      {tab === "ready" && <KbHealthOverview fill={fill} onData={setHead} />}
      {tab === "plan" && <><MonthPlan /><RevisionMonthly /></>}
    </>
  );
}
