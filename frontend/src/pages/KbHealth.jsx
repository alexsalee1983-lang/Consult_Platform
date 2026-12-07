import { useSearchParams } from "react-router";
import { isKnowledge, useAuth } from "../auth.jsx";
import { TopBar } from "../components/common.jsx";
import KbHealthOverview from "./KbHealthOverview.jsx";
import KbLinkPool from "./KbLinkPool.jsx";
import KbMap from "./KbMap.jsx";
import KbRuleCards from "./KbRuleCards.jsx";
import KbUsage from "./KbUsage.jsx";

// 五期 A52 知识健康（知识中心改版方案 v3.1 第三节）：原“知识地图与健康”“就绪度看板”“知识使用统计”合成一页，
// 所有业务角色只读；逐条明细（贡献者、待复审、反馈条目、专家校准、使用统计）只给知识专家、知识管理员。
// 五期 A64：就绪度是主视图（默认页，缺格标出在等什么），覆盖与缺口是下钻明细。
// 六期 A64（含 A98，知识健康口径 v3.3）：只有一个口径 B70 对账——首页是健康总览（KbHealthOverview），
// 取消“覆盖与缺口”页签、就绪度并入可写率；KbMap 降为库存统计（条数、来源、贡献），只给知识专家、知识管理员，不判红绿。
export const HEALTH_TABS = [
  { id: "ready", label: "健康总览" },
  { id: "stock", label: "库存统计", knowledgeOnly: true },
  { id: "usage", label: "使用与反馈", knowledgeOnly: true },
];

export default function KbHealth() {
  const { user } = useAuth();
  const knowledge = isKnowledge(user);
  const [params, setParams] = useSearchParams();
  const tabs = HEALTH_TABS.filter((t) => knowledge || !t.knowledgeOnly);
  const tab = tabs.find((t) => t.id === params.get("tab"))?.id || "ready";
  return (
    <>
      <TopBar cap="知识中心 · 所有人只读" title="知识健康" />
      {tabs.length > 1 && <div className="tabs" role="tablist" aria-label="知识健康分页">
        {tabs.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} className={tab === t.id ? "on" : undefined}
            onClick={() => setParams(t.id === "ready" ? {} : { tab: t.id })}>{t.label}</button>
        ))}
      </div>}
      {tab === "stock" && <KbMap embed knowledge={knowledge} />}
      {/* 六期 B72、B73：四类卡的处理入口只在从我的任务点进来（?discovery=1）时展开；平时首屏只放一个计数小块（#905） */}
      {tab === "ready" && knowledge && <KbRuleCards summary={!params.get("discovery")} />}
      {tab === "ready" && <KbHealthOverview />}
      {/* #911：待挂载池、本体变更卡从我的任务点进来（?pool=1）时以抽屉打开，就地处理 */}
      {knowledge && params.get("pool") && <KbLinkPool onClose={() => { params.delete("pool"); setParams(params); }} />}
      {tab === "usage" && <KbUsage />}
    </>
  );
}
