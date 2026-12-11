import { Navigate, useSearchParams } from "react-router";
import { hasRole, isKnowledge, useAuth } from "../auth.jsx";
import { PageHeader } from "../components/kit.jsx";
import KbHealthOverview from "./KbHealthOverview.jsx";
import { MonthPlan, RevisionMonthly } from "./KbHealthPlan.jsx";
import KbRuleCards from "./KbRuleCards.jsx";

// 五期 A52 知识健康（知识中心改版方案 v3.1 第三节）：原“知识地图与健康”“就绪度看板”“知识使用统计”合成一页，
// 所有业务角色只读；逐条明细（贡献者、待复审、反馈条目、专家校准、使用统计）只给知识专家、知识管理员。
// 五期 A64：就绪度是主视图（默认页，缺格标出在等什么），覆盖与缺口是下钻明细。
// 六期 A64（含 A98，知识健康口径 v3.3）：只有一个口径 B70 对账——首页是健康总览（KbHealthOverview），
// 取消“覆盖与缺口”页签、就绪度并入可写率。
// 六期 A141：库存统计（KbMap）、使用与反馈（KbUsage）两个页签由知识全景（/kb/panorama）替代，旧 ?tab=stock / usage 跳过去。
export const HEALTH_TABS = [
  { id: "ready", label: "健康总览" },
];
const MOVED = ["stock", "usage"];

export default function KbHealth() {
  const { user } = useAuth();
  const knowledge = isKnowledge(user);
  const [params, setParams] = useSearchParams();
  const tabs = HEALTH_TABS.filter((t) => knowledge || !t.knowledgeOnly);
  const tab = tabs.find((t) => t.id === params.get("tab"))?.id || "ready";
  if (MOVED.includes(params.get("tab"))) return <Navigate to="/kb/panorama" replace />;
  // 六期 A138（54-v4 F01/F02）：旧待挂载池入口 ?pool=1 改道到缺口与补齐的“待挂载池”类别
  if (params.get("pool")) return <Navigate to="/kb/gaps?kind=pool" replace />;
  return (
    <>
      <PageHeader cap="知识中心 · 所有人只读" title="知识健康" />
      {tabs.length > 1 && <div className="tabs" role="tablist" aria-label="知识健康分页">
        {tabs.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} className={tab === t.id ? "on" : undefined}
            onClick={() => setParams(t.id === "ready" ? {} : { tab: t.id })}>{t.label}</button>
        ))}
      </div>}
      {/* 六期 A156：健康总览只留计数；处理在我的任务直达的单卡页（/kb/card/…） */}
      {tab === "ready" && knowledge && <KbRuleCards />}
      {tab === "ready" && <KbHealthOverview fill={knowledge || hasRole(user, "project_lead")} />}
      {/* #1205：月度计划（B50/B73）与回流学习汇总（B51），所有业务角色只读，知识管理员可调优先级 */}
      {tab === "ready" && <MonthPlan />}
      {tab === "ready" && <RevisionMonthly />}
    </>
  );
}
