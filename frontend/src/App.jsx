import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Link, Navigate, Outlet, Route, Routes, useLocation, useParams, useSearchParams } from "react-router";
import { api } from "./api.js";
import { hasBusinessRole, HomeRedirect, isSysAdmin, NotFound, PASSWORD_PATH, RequireAuth, RequireBusiness, RequirePage, useAuth } from "./auth.jsx";
import { Loading, NetBanner } from "./components/common.jsx";
import { ConflictBar, UndoBar } from "./components/EditBars.jsx";
import GlobalSearch from "./components/GlobalSearch.jsx";
import GlobalKeys from "./components/GlobalKeys.jsx";
import Sidebar from "./components/Sidebar.jsx";
import Breadcrumb from "./components/Breadcrumb.jsx";
import SysTabs from "./components/SysTabs.jsx";
import { ADMIN_TABS, AUDIT_TABS, KB_OPS_TABS } from "./systemTabs.js";
import ErrorBoundary from "./components/ErrorBoundary.jsx";   // 六期 A184 路由级错误边界
import Login from "./pages/Login.jsx";
import FromBack from "./components/FromBack.jsx";
import TopIcons from "./components/TopIcons.jsx";
import NotifyCenter from "./components/NotifyCenter.jsx";
import { useHashScroll } from "./hashScroll.js";   // 六期 A187 #锚点滚动
import { startPerfSender, track, usePageTiming } from "./speed.js";   // 六期 A250 0.1s 分层目标
import { delivStep, delivTo, DM_TABS, MANAGE, NODES, PACK_PARTS, pageTitle, partTo } from "./cockpit/navTree.js";
import { delivName } from "./delivNames.js";
import { afterHref, LEGACY_SEGS, legacyAction, legacyAfterSid, legacyOnsite } from "./onsiteLegacy.js";   // issue 1595 旧路由并入现场调研

// #1195：路由页按需加载（React.lazy 按路由拆包，主包只留外壳）。每页自带 Suspense，切页时外壳与项目框架不闪
function lazyPage(load, name = "default") {
  const Page = lazy(() => load().then((m) => ({ default: m[name] })));
  return function LazyPage(props) {
    return <Suspense fallback={<Loading />}><Page {...props} /></Suspense>;
  };
}
// #1586：待你处理条按需加载（入口包体积预算 125KB），加载中不占位
const KbPendingLazy = lazy(() => import("./components/KbPending.jsx"));
const KbPending = (props) => <Suspense fallback={null}><KbPendingLazy {...props} /></Suspense>;
// #2443：知识运营页头“进展汇总”四数（v10 kopsk），同样按需加载
const KbOpsSummaryLazy = lazy(() => import("./components/KbOpsSummary.jsx"));
const KbOpsSummary = () => <Suspense fallback={null}><KbOpsSummaryLazy /></Suspense>;
// issue 2617（v10.2 kopsk）：页头 系统 › 知识运营 + 状态条只出一次，各页签页不再各带标题
const KbOpsHeadLazy = lazy(() => import("./components/KbOpsSummary.jsx").then((m) => ({ default: m.OpsHead })));
const KbOpsHead = () => <Suspense fallback={null}><KbOpsHeadLazy /></Suspense>;
// issue 2563：顾问对话抽屉（含对话组件）按需加载，入口包守住 125KB 预算；加载中不占位
const AdvisorDrawerLazy = lazy(() => import("./components/AdvisorDrawer.jsx"));
const AdvisorDrawer = (props) => <Suspense fallback={null}><AdvisorDrawerLazy {...props} /></Suspense>;
const Audit = lazyPage(() => import("./pages/Audit.jsx"));
const AuditDeletions = lazyPage(() => import("./pages/AuditDeletions.jsx"));
const Deletions = lazyPage(() => import("./pages/Deletions.jsx"));
const Indicators = lazyPage(() => import("./pages/Indicators.jsx"));
const QualityIncidents = lazyPage(() => import("./pages/QualityIncidents.jsx"));
const MyTasks = lazyPage(() => import("./pages/MyTasks.jsx"));
const KbCard = lazyPage(() => import("./pages/KbCard.jsx"));
const Deliverable = lazyPage(() => import("./pages/Deliverable.jsx"));
const KbBatches = lazyPage(() => import("./pages/KbBatches.jsx"));
const KbIntake = lazyPage(() => import("./pages/KbIntake.jsx"));
const KbHealth = lazyPage(() => import("./pages/KbHealth.jsx"));
const KbGaps = lazyPage(() => import("./pages/KbGaps.jsx"));
const KbPanorama = lazyPage(() => import("./pages/KbPanorama.jsx"));
const SettingsRules = lazyPage(() => import("./pages/SettingsRules.jsx"));   // 六期 C2
const SystemHub = lazyPage(() => import("./pages/SystemHub.jsx"));
const KbOpsMetrics = lazyPage(() => import("./pages/KbOpsMetrics.jsx"));
const AdminStatus = lazyPage(() => import("./pages/AdminStatus.jsx"));
const PlatformSettings = lazyPage(() => import("./pages/Settings.jsx"));
const KbSources = lazyPage(() => import("./pages/KbSources.jsx"));
const KbPoison = lazyPage(() => import("./pages/KbPoison.jsx"));
const Overview = lazyPage(() => import("./pages/Overview.jsx"));
const Password = lazyPage(() => import("./pages/Password.jsx"));
const Projects = lazyPage(() => import("./pages/Projects.jsx"));
const PortfolioPage = lazyPage(() => import("./pages/Projects.jsx"), "PortfolioPage");   // issue 2071：60-v10 左栏三项入口
const DeletionsPage = lazyPage(() => import("./pages/Projects.jsx"), "DeletionsPage");
const Help = lazyPage(() => import("./pages/Help.jsx"));                                  // issue 2071：练习项目入口移到帮助页
const ClosePage = lazyPage(() => import("./pages/ProjectPages.jsx"), "ClosePage"), MeetingPage = lazyPage(() => import("./pages/ProjectPages.jsx"), "MeetingPage"), ProjectLayout = lazyPage(() => import("./pages/ProjectPages.jsx"), "ProjectLayout"), StepPending = lazyPage(() => import("./pages/ProjectPages.jsx"), "StepPending");
const DeliveryManagePage = lazyPage(() => import("./pages/Delivery.jsx"), "DeliveryManagePage"), DeliverySettingsPage = lazyPage(() => import("./pages/Delivery.jsx"), "DeliverySettingsPage");
const ReportPage = lazyPage(() => import("./pages/StepPages2.jsx"), "ReportPage"), OnsiteRunPage = lazyPage(() => import("./pages/StepPages2.jsx"), "OnsiteRunPage");   // 六期 #1147 报告；issue 1595 现场调研（回收、验证并入）
const PlanPolicyPage = lazyPage(() => import("./pages/PlanPolicy.jsx"), "PlanPolicyPage");
const PrepPage = lazyPage(() => import("./pages/PrepPage.jsx"), "PrepPage");   // 六期 #1179 访谈准备（替换四期输入页）
const StrictPage = lazyPage(() => import("./pages/StrictPage.jsx"), "StrictPage");   // 六期 A220 严格保护五步页（issue 1516）
const ProjectFactsPage = lazyPage(() => import("./pages/ProjectFactsPage.jsx"), "ProjectFactsPage");   // 六期 工序 v2 立项 · 项目全景
const FactsPage = lazyPage(() => import("./pages/FactsPage.jsx"), "FactsPage");   // 六期 #1180 事实清单工作台
const KickoffPack = lazyPage(() => import("./components/KickoffPack.jsx"));
const Models = lazyPage(() => import("./pages/Models.jsx"));
const RuntimeConfig = lazyPage(() => import("./pages/RuntimeConfig.jsx"));
const Users = lazyPage(() => import("./pages/Users.jsx"));

// 六期 A142：知识运营、平台管理四页签（原地址照旧可开，外面多一排页签）
// #1586：知识运营页签之上放“待你处理：例外 N · 下发包异常 N · 投毒 N”（总成 v3.5 6.0 第 1 条）
// #2443：其下“进展汇总”四数跨页签常驻（v10 kopsk）
const Ops = ({ children }) => <><KbOpsHead /><KbPending page="ops" /><KbOpsSummary /><SysTabs tabs={KB_OPS_TABS} label="知识运营">{children}</SysTabs></>;
const AuditTabs = ({ children }) => <SysTabs tabs={AUDIT_TABS} label="审计日志">{children}</SysTabs>;
const Admin = ({ children }) => <SysTabs tabs={ADMIN_TABS} label="平台管理">{children}</SysTabs>;

// 六期 A189：#913 下线的旧入口（通知、书签里可能还存着）按角色回首页；其余未知地址出 404

// 左栏一栏到底（五期 A51 → 六期 A139 左栏 v3）；顶部一行：面包屑 + 全局搜索（六期 A127）+ 右上角顾问对话
function Shell() {
  const { pathname } = useLocation();
  useHashScroll();
  usePageTiming(pathname);   // 六期 A250：页面切换耗时埋点（只记页面与耗时）
  // 六期 F.11（#1844）：埋点缓冲定时送到指标看板“速度”块；送不出不影响页面
  useEffect(() => startPerfSender((rows) => api.reportClientPerf(rows).catch(() => {})), []);   // 可忽略：埋点送不出不影响页面
  return (
    <RequireAuth>
      <div className="layout">
        <Sidebar />
        {/* 六期 A139：顶部一行左边面包屑（只在项目里），右边全局图标条（A186，54-v4 P08）、全局搜索（A127）与固定顾问对话入口 */}
        <main className="content"><div className="topline"><Breadcrumb /><TopIcons /><NotifyCenter /><GlobalSearch /><GlobalKeys /></div><NetBanner /><ConflictBar /><FromBack /><ErrorBoundary resetKey={pathname}><Outlet /></ErrorBoundary><UndoBar /></main>
      </div>
    </RequireAuth>
  );
}

// 业务页面：只有业务角色能看（三权分立）。五期 A63：每页右侧一个顾问对话入口；项目里的由 WithAdvisor 带项目，
// 其余页为公司知识问答（全屏对话页本身不再挂入口）
function Business() {
  const { pathname } = useLocation();
  const { user } = useAuth();
  // #968（54-v4 P20）：系统管理员只看“我的任务”里的系统例外卡（网关排队超阈值等），不开顾问抽屉、不进其他业务页
  if (pathname === "/my-tasks" && isSysAdmin(user) && !hasBusinessRole(user)) return <Outlet />;
  const outside = !/^\/project(\/|$)/.test(pathname);
  return <RequireBusiness><Outlet />{outside && <AdvisorDrawer />}</RequireBusiness>;
}

function OverviewPage() {
  const { code } = useParams();
  const [q] = useSearchParams();
  return <Overview key={`${code}:${q.get("focus") || ""}`} code={code} focus={q.get("focus") || undefined} />;
}

// 项目内导航页：路由参数 code 传给页面组件（页面组件不依赖路由，便于组件测试）
function withCode(Page) {
  return function ProjectRoute() {
    const { code } = useParams();
    return <Page code={code} />;
  };
}

// issue 1595：回收（n2-back）、验证（n2-verify）及现场旧页签（调研助手 / 访谈记录 / 观察 / 驻场日报）并入现场调研，旧书签替换跳转
function legacyOnsiteRoute(seg, Page) {
  return function OnsiteRoute() {
    const { code } = useParams();
    const { search } = useLocation();
    const action = legacyAction(seg, search);
    useEffect(() => { if (action) track(`/project/${code}/${seg}`, action, 0); }, [code, action]);   // issue 1858：命中记一次（页面归一成 :code，不记原文）
    const sid = legacyAfterSid(search);
    if (sid !== null) return <AfterJump code={code} sid={sid} />;
    const to = legacyOnsite(code, seg, search);
    return to ? <Navigate to={to} replace /> : Page ? <Page code={code} /> : null;
  };
}
// 场次“会后”段（总成 F.12）：取场次看有没有待确认要点再跳；取不到按无场次去回收
function AfterJump({ code, sid }) {
  const [to, setTo] = useState(null);
  useEffect(() => {
    let live = true;
    const pick = (rows) => (Array.isArray(rows) ? rows : rows?.sessions || []).find((s) => String(s.id) === sid) || null;
    Promise.resolve().then(() => api.research.sessions(code)).then((r) => pick(r), () => null).then((s) => { if (live) setTo(afterHref(code, s)); });
    return () => { live = false; };
  }, [code, sid]);
  return to ? <Navigate to={to} replace /> : <Loading />;
}
const Prep = withCode(PrepPage), Meeting = withCode(MeetingPage),
  Settings = withCode(DeliverySettingsPage), Manage = withCode(DeliveryManagePage), Kickoff = withCode(KickoffPack), Close = withCode(ClosePage), OnsiteRun = legacyOnsiteRoute("n2-run", OnsiteRunPage),
  ProjectFacts = withCode(ProjectFactsPage);

// #1146：其余四个会议节点同一个会议页，按工序取各自的回流
const meetAt = (seg) => withCode((props) => <MeetingPage {...props} seg={seg} />);
const MEET_PAGES = Object.fromEntries(["n3-meet", "n4-meet", "n5-meet", "mm"].map((s) => [s, meetAt(s)]));
// #1146：中期汇报、方案评审、结项汇报三个材料页同一个组件，按工序取来源与导出
// 六期 A250 渲染块拆分：材料页按需加载，不进主包（段名与 SlidesPage.jsx 的 SLIDES 键一致）
const SlidesPage = lazyPage(() => import("./components/SlidesPage.jsx"));
const SLIDE_PAGES = { "n5-slides": withCode((props) => <SlidesPage {...props} seg="n5-slides" />) };
// issue 2024（60-v10 p59-mid-pack / p59-plan-pack）：中期材料、方案材料各一页，原子项成页内页签（?part=）；旧地址 n3-facts / n3-slides / n4-slides 见 onsiteLegacy.js
function PackPage({ code, seg, parts }) {
  const [q] = useSearchParams();
  const part = PACK_PARTS[seg].some(([k]) => k && k === q.get("part")) ? q.get("part") : "";
  const Part = parts[part];
  return (
    <>
      <nav className="u-tabs" aria-label={`${pageTitle(seg)}页签`}>{/* 同 Delivery.jsx Tabs；那个文件按需加载，这里不引 */}
        {PACK_PARTS[seg].map(([k, n]) => <Link key={k} to={partTo(code, seg, k)} className={k === part ? "on" : undefined} aria-current={k === part ? "page" : undefined}>{n}</Link>)}
      </nav>
      <Part code={code} />
    </>
  );
}
const MidSlides = (props) => <SlidesPage {...props} seg="n3-slides" />, PlanSlides = (props) => <SlidesPage {...props} seg="n4-slides" />;
const MidMaterials = withCode(({ code }) => <PackPage code={code} seg="n3-report" parts={{ facts: FactsPage, "": ReportPage, slides: MidSlides }} />);
const PlanMaterials = withCode(({ code }) => <PackPage code={code} seg="n4-plan" parts={{ "": PlanPolicyPage, slides: PlanSlides }} />);

// 六期 A127：左栏工序树每个子项一条路由。已有页面先挂到最贴近的子项，其余子项的页面由 A128 起陆续上线，暂显“待上线”
export const STEP_PAGES = { "p0-facts": ProjectFacts, "n1-mat": Kickoff, "n1-meet": Meeting, "n2-prep": Prep, "n2-run": OnsiteRun, ...Object.fromEntries(LEGACY_SEGS.map((s) => [s, legacyOnsiteRoute(s)])), "n3-report": MidMaterials, "n4-plan": PlanMaterials, "n5-close": Close, ...MEET_PAGES, ...SLIDE_PAGES, settings: Settings, strict: withCode(StrictPage), ...Object.fromEntries(DM_TABS.map(([s]) => [s, Manage])) };
export const STEP_SEGS = [...new Set([...Object.values(NODES).flat().flatMap((n) => n[2].map((k) => k[0])), ...MANAGE.map((m) => m[0]), "strict", ...DM_TABS.map((m) => m[0]), ...LEGACY_SEGS])];   // A237：旧调研地址留在路由表里兼容跳转
const Pending = withCode(StepPending);
// 交付管理四页签（docs / plan / change / exc）同一页 DeliveryManagePage，页签由它按路径末段定（六期 A171）
// #1236：?d= 交付件时在工序页下方挂统一工作台（示意 54 v4“编辑都在各工序页的统一工作台里”）；落错页（例如旧任务卡的 docs?d=D5）转到所属工序页
export function StepRoute({ seg }) {
  const { code } = useParams();
  const [q] = useSearchParams();
  const d = q.get("d") || "";
  const Page = STEP_PAGES[seg] || Pending;
  if (d && (d === "D4" || delivStep(d) !== seg) && delivStep(d) !== "docs") {
    const rest = new URLSearchParams(q);
    rest.delete("d");
    const r = rest.toString();
    return <Navigate to={`${delivTo(code, d)}${r ? `&${r}` : ""}`} replace />;
  }
  return <><Page />{d && <Workbench key={d} code={code} dcode={d} />}</>;
}

function Workbench({ code, dcode }) {
  const box = useRef(null);
  useEffect(() => { box.current?.scrollIntoView?.({ block: "start" }); }, [dcode]);
  return (
    <section ref={box} className="mt12" id="wb" aria-label="交付件工作台">
      <h2 className="h2">工作台 · {delivName(dcode)}</h2>
      <Deliverable code={code} dcode={dcode} />
    </section>
  );
}

// issue 2013（总成 9.2 / F.12）：旧侧栏“交付件”入口 /deliverables 下线，交付件在 交付管理 › 交付件 页签；旧书签兼容跳转一个基线，命中记一次埋点
export function LegacyDeliverables() {
  const { code } = useParams();
  const { search } = useLocation();
  useEffect(() => { track(`/project/${code}/deliverables`, "legacy.deliverables", 0); }, [code]);
  return <Navigate to={{ pathname: `/project/${encodeURIComponent(code)}/docs`, search }} replace />;
}

// 四期 A41：顾问对话抽屉挂在驾驶舱外层，各页共用，切页不换会话
function WithAdvisor() {
  const { code } = useParams();
  return <><ProjectLayout /><AdvisorDrawer code={code} /></>;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route element={<Shell />}>
        <Route index element={<HomeRedirect />} />
        <Route element={<Business />}>
          <Route path="/my-tasks" element={<MyTasks />} />
          <Route path="/projects" element={<Projects />} />
          <Route path="/portfolio" element={<RequirePage page="portfolio"><PortfolioPage /></RequirePage>} />
          <Route path="/deletions" element={<RequirePage page="portfolio"><DeletionsPage /></RequirePage>} />{/* 业务负责人终确认；审计员只读在 /audit/deletions */}
          <Route path="/help" element={<Help />} />
          <Route path="/project/:code" element={<WithAdvisor />}>
            <Route index element={<OverviewPage />} />
            {STEP_SEGS.map((seg) => <Route key={seg} path={seg} element={<StepRoute seg={seg} />} />)}
            <Route path="deliverables" element={<LegacyDeliverables />} />
            <Route path="*" element={<NotFound />} />
          </Route>
          <Route path="/indicators" element={<RequirePage page="indicators"><Indicators /></RequirePage>} />
          <Route path="/quality-incidents" element={<RequirePage page="quality"><QualityIncidents /></RequirePage>} />
          <Route path="/kb/intake" element={<KbIntake />} />
          <Route path="/kb/health" element={<KbHealth />} />
          <Route path="/kb/card/:kind" element={<KbCard />} />
          {/* 六期 A141 知识全景替代知识地图（KbMap）、使用统计（KbUsage） */}
          <Route path="/kb/panorama" element={<RequirePage page="panorama"><KbPanorama /></RequirePage>} />
          <Route path="/kb/gaps" element={<RequirePage page="gaps"><KbGaps /></RequirePage>} />
          <Route path="/kb/batches" element={<RequirePage page="kbBatches"><Ops><KbBatches /></Ops></RequirePage>} />
          <Route path="/kb/sources" element={<RequirePage page="kbSources"><Ops><KbSources /></Ops></RequirePage>} />
          <Route path="/kb/poison" element={<RequirePage page="kbPoison"><Ops><KbPoison /></Ops></RequirePage>} />
          <Route path="/kb/ops/metrics" element={<RequirePage page="kbMetrics"><Ops><KbOpsMetrics /></Ops></RequirePage>} />
        </Route>
        <Route path="/system" element={<SystemHub />} />
        <Route path="/settings" element={<PlatformSettings />} />
        <Route path="/settings/rules" element={<RequirePage page="rules"><SettingsRules /></RequirePage>} />
        <Route path="/audit" element={<RequirePage page="audit"><Audit /></RequirePage>} />{/* issue 2621：v10.2 审计日志无页签，删除记录走页头“删除记录 →” */}
        <Route path="/audit/deletion-records" element={<RequirePage page="audit"><AuditTabs><AuditDeletions /></AuditTabs></RequirePage>} />
        <Route path="/audit/deletions" element={<RequirePage page="audit"><Deletions readOnly /></RequirePage>} />
        <Route path="/admin/users" element={<RequirePage page="platform"><Admin><Users /></Admin></RequirePage>} />
        <Route path="/admin/models" element={<RequirePage page="platform"><Admin><Models /></Admin></RequirePage>} />
        <Route path="/admin/runtime-config" element={<RequirePage page="platform"><Admin><RuntimeConfig /></Admin></RequirePage>} />
        <Route path="/admin/status" element={<RequirePage page="platform"><Admin><AdminStatus /></Admin></RequirePage>} />
        <Route path={PASSWORD_PATH} element={<Password />} />
        <Route path="*" element={<NotFound />} />{/* 六期 A189（N-08）：未知地址出 404，不再静默回首页 */}
      </Route>
      </Routes>
  );
}
