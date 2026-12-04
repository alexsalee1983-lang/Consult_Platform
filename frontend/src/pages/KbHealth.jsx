import { useSearchParams } from "react-router";
import { isKnowledge, useAuth } from "../auth.jsx";
import { TopBar } from "../components/common.jsx";
import KbHealthOverview from "./KbHealthOverview.jsx";
import KbMap from "./KbMap.jsx";
import KbReadiness from "./KbReadiness.jsx";
import KbUsage from "./KbUsage.jsx";

// 五期 A52 知识健康（知识中心改版方案 v3.1 第三节）：原“知识地图与健康”“就绪度看板”“知识使用统计”合成一页，
// 所有业务角色只读；逐条明细（贡献者、待复审、反馈条目、专家校准、使用统计）只给知识专家、知识管理员。
// 五期 A64：就绪度是主视图（默认页，缺格标出在等什么），覆盖与缺口是下钻明细。
// 六期 A64：就绪度页顶部是各产品近期可写率 + 产品 × 统一控制域热力格（KbHealthOverview），章节 × 槽位明细在其下。
export const HEALTH_TABS = [
  { id: "ready", label: "就绪度" },
  { id: "cover", label: "覆盖与缺口" },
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
      <div className="tabs" role="tablist" aria-label="知识健康分页">
        {tabs.map((t) => (
          <button key={t.id} type="button" role="tab" aria-selected={tab === t.id} className={tab === t.id ? "on" : undefined}
            onClick={() => setParams(t.id === "ready" ? {} : { tab: t.id })}>{t.label}</button>
        ))}
      </div>
      {tab === "cover" && <KbMap embed knowledge={knowledge} />}
      {tab === "ready" && <><KbHealthOverview /><h2 className="h2">再往下：章节 × 槽位</h2><KbReadiness embed /></>}
      {tab === "usage" && <KbUsage />}
    </>
  );
}
