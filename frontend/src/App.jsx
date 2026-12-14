import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Link, Navigate, Outlet, Route, Routes, useLocation, useParams, useSearchParams } from "react-router";
import { api } from "./api.js";
import { hasBusinessRole, HomeRedirect, isSysAdmin, NotFound, PASSWORD_PATH, RequireAuth, RequireBusiness, RequirePage, useAuth } from "./auth.jsx";
import { Loading, NetBanner, ProjectLoading } from "./components/common.jsx";
import { EmptyState } from "./components/kit.jsx";
import GlobalSearch from "./components/GlobalSearch.jsx";
import Sidebar from "./components/Sidebar.jsx";
import Breadcrumb from "./components/Breadcrumb.jsx";
import AdvisorDrawer from "./components/AdvisorDrawer.jsx";
import SysTabs from "./components/SysTabs.jsx";
import { ADMIN_TABS, AUDIT_TABS, KB_OPS_TABS } from "./systemTabs.js";
import ErrorBoundary from "./components/ErrorBoundary.jsx";   // 六期 A184 路由级错误边界
import Login from "./pages/Login.jsx";
import FromBack from "./components/FromBack.jsx";
import TopIcons from "./components/TopIcons.jsx";
import NotifyCenter from "./components/NotifyCenter.jsx";
import { useHashScroll } from "./hashScroll.js";   // 六期 A187 #锚点滚动
import { delivStep, delivTo, DM_TABS, LEGACY, MANAGE, NODES } from "./cockpit/navTree.js";
import { delivName } from "./delivNames.js";
import SlidesPage, { SLIDES } from "./components/SlidesPage.jsx";

// #1195：路由页按需加载（React.lazy 按路由拆包，主包只留外壳）。每页自带 Suspense，切页时外壳与项目框架不闪
function lazyPage(load, name = "default") {
  const Page = lazy(() => load().then((m) => ({ default: m[name] })));
  return function LazyPage(props) {
    return <Suspense fallback={<Loading />}><Page {...props} /></Suspense>;
  };
}
const Audit = lazyPage(() => import("./pages/Audit.jsx"));
const AuditDeletions = lazyPage(() => import("./pages/AuditDeletions.jsx"));
const Deletions = lazyPage(() => import("./pages/Deletions.jsx"));
const Indicators = lazyPage(() => import("./pages/Indicators.jsx"));
const QualityIncidents = lazyPage(() => import("./pages/QualityIncidents.jsx"));
const MyTasks = lazyPage(() => import("./pages/MyTasks.jsx"));
const KbCard = lazyPage(() => import("./pages/KbCard.jsx"));
const LegacyKbPage = lazyPage(() => import("./pages/KbCard.jsx"), "LegacyKbPage");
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
const ClosePage = lazyPage(() => import("./pages/ProjectPages.jsx"), "ClosePage"), MeetingPage = lazyPage(() => import("./pages/ProjectPages.jsx"), "MeetingPage"), ProjectLayout = lazyPage(() => import("./pages/ProjectPages.jsx"), "ProjectLayout"), StepPending = lazyPage(() => import("./pages/ProjectPages.jsx"), "StepPending");
const DeliveryManagePage = lazyPage(() => import("./pages/Delivery.jsx"), "DeliveryManagePage"), DeliverySettingsPage = lazyPage(() => import("./pages/Delivery.jsx"), "DeliverySettingsPage");
const ContractPage = lazyPage(() => import("./pages/InitPages.jsx"), "ContractPage"), PrecheckPage = lazyPage(() => import("./pages/InitPages.jsx"), "PrecheckPage"), TeamPage = lazyPage(() => import("./pages/InitPages.jsx"), "TeamPage");   // 六期 #1147 立项三页
const BackPage = lazyPage(() => import("./pages/StepPages2.jsx"), "BackPage"), ReportPage = lazyPage(() => import("./pages/StepPages2.jsx"), "ReportPage"), VerifyPage = lazyPage(() => import("./pages/StepPages2.jsx"), "VerifyPage"), OnsiteRunPage = lazyPage(() => import("./pages/StepPages2.jsx"), "OnsiteRunPage");   // 六期 #1147 回收 / 验证 / 报告
const PlanPolicyPage = lazyPage(() => import("./pages/PlanPolicy.jsx"), "PlanPolicyPage");
const PrepPage = lazyPage(() => import("./pages/PrepPage.jsx"), "PrepPage");   // 六期 #1179 访谈准备（替换四期输入页）
const FactsPage = lazyPage(() => import("./pages/FactsPage.jsx"), "FactsPage");   // 六期 #1180 事实清单工作台
const KickoffPack = lazyPage(() => import("./components/KickoffPack.jsx"));
const Models = lazyPage(() => import("./pages/Models.jsx"));
const RuntimeConfig = lazyPage(() => import("./pages/RuntimeConfig.jsx"));
const Users = lazyPage(() => import("./pages/Users.jsx"));

// 六期 A142：知识运营、平台管理四页签（原地址照旧可开，外面多一排页签）
const Ops = ({ children }) => <SysTabs tabs={KB_OPS_TABS} label="知识运营">{children}</SysTabs>;
const AuditTabs = ({ children }) => <SysTabs tabs={AUDIT_TABS} label="审计日志">{children}</SysTabs>;
const Admin = ({ children }) => <SysTabs tabs={ADMIN_TABS} label="平台管理">{children}</SysTabs>;

// 六期 A189：#913 下线的旧入口（通知、书签里可能还存着）按角色回首页；其余未知地址出 404
const RETIRED = ["/workbench", "/kb/search", "/kb/map", "/kb/readiness", "/kb/usage"];

// 左栏一栏到底（五期 A51 → 六期 A139 左栏 v3）；顶部一行：面包屑 + 全局搜索（六期 A127）+ 右上角顾问对话
function Shell() {
  const { pathname } = useLocation();
  useHashScroll();
  return (
    <RequireAuth>
      <div className="layout">
        <Sidebar />
        {/* 六期 A139：顶部一行左边面包屑（只在项目里），右边全局图标条（A186，54-v4 P08）、全局搜索（A127）与固定顾问对话入口 */}
        <main className="content"><div className="topline"><Breadcrumb /><TopIcons /><NotifyCenter /><GlobalSearch /></div><NetBanner /><FromBack /><ErrorBoundary resetKey={pathname}><Outlet /></ErrorBoundary></main>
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
const Prep = withCode(PrepPage), Meeting = withCode(MeetingPage),
  Settings = withCode(DeliverySettingsPage), Manage = withCode(DeliveryManagePage), Kickoff = withCode(KickoffPack), Close = withCode(ClosePage), OnsiteRun = withCode(OnsiteRunPage),
  PlanPolicy = withCode(PlanPolicyPage), Contract = withCode(ContractPage), Team = withCode(TeamPage), Precheck = withCode(PrecheckPage),
  Back = withCode(BackPage), Verify = withCode(VerifyPage), Report = withCode(ReportPage), Facts = withCode(FactsPage);   // 六期 A129 方案与制度（关键方向条）

// #1146：其余四个会议节点同一个会议页，按工序取各自的回流
const meetAt = (seg) => withCode((props) => <MeetingPage {...props} seg={seg} />);
const MEET_PAGES = Object.fromEntries(["n3-meet", "n4-meet", "n5-meet", "mm"].map((s) => [s, meetAt(s)]));
// #1146：中期汇报、方案评审、结项汇报三个材料页同一个组件，按工序取来源与导出
const SLIDE_PAGES = Object.fromEntries(Object.keys(SLIDES).map((s) => [s, withCode((props) => <SlidesPage {...props} seg={s} />)]));

// 六期 A127：左栏工序树每个子项一条路由。已有页面先挂到最贴近的子项，其余子项的页面由 A128 起陆续上线，暂显“待上线”
const STEP_PAGES = { "p0-contract": Contract, "p0-team": Team, "p0-kb": Precheck, "n1-mat": Kickoff, "n1-meet": Meeting, "n2-prep": Prep, "n2-run": OnsiteRun, "n2-back": Back, "n2-verify": Verify, "n3-facts": Facts, "n3-report": Report, "n4-plan": PlanPolicy, "n5-close": Close, ...MEET_PAGES, ...SLIDE_PAGES, settings: Settings, ...Object.fromEntries(DM_TABS.map(([s]) => [s, Manage])) };
const STEP_SEGS = [...new Set([...Object.values(NODES).flat().flatMap((n) => n[2].map((k) => k[0])), ...MANAGE.map((m) => m[0]), ...DM_TABS.map((m) => m[0])])];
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

// 六期 #1134 D34：旧地址转到“我的项目”页签时保留 ?focus= / ?id= 等参数，目标页才能定位到那一行
function TabRedirect({ tab }) {
  const { search } = useLocation();
  const rest = search.replace(/^\?/, "");
  return <Navigate to={`/projects?tab=${tab}${rest ? `&${rest}` : ""}`} replace />;
}

// 四期交付链的旧路由（任务箱、通知里存的链接）转到新路由，保留 ?筛选 与 #锚点
function Legacy({ to }) {
  const { code } = useParams();
  const { search, hash } = useLocation();
  return <Navigate to={`/project/${encodeURIComponent(code)}/${to}${search}${hash}`} replace />;
}

// #1236：独立交付件页下线，旧地址（通知、书签里存的）转到所属工序页的工作台，保留 ?from= 等参数
export function DeliverableRedirect() {
  const { code, dcode } = useParams();
  const { search } = useLocation();
  const to = delivTo(code, dcode);
  const rest = search.replace(/^\?/, "");
  return <Navigate to={`${to}${rest ? `&${rest}` : ""}`} replace />;
}

// #1236：全屏对话页下线，旧地址回到原页（项目里回驾驶舱）并打开右侧抽屉
export function ChatRedirect() {
  const { code } = useParams();
  return <Navigate to={code ? `/project/${encodeURIComponent(code)}` : "/my-tasks"} state={{ openAdvisor: true }} replace />;
}

// 侧栏“交付件”入口（原名“交付件审阅”，负责人 2026-11-26 同意改名：页面已含起草、评审、签署、客户确认四模式）：先打开待签署的，其次起草中的，否则 D1
export function DeliverableHome() {
  const { code } = useParams();
  const { user } = useAuth();
  const [state, setState] = useState({ target: null, error: null });   // target：null 加载中，""没有交付件
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let live = true;
    setState({ target: null, error: null });
    // 成员列表只用来分辨“项目经理先开待签署的”；取不到按顾问处理（先开起草中的），不影响能否进入页面
    const mgr = api.members(code).then((ms) => ms.some((m) => m.username === user?.username && m.project_role === "manager")).catch(() => false);
    Promise.all([api.project(code), mgr]).then(([p, isMgr]) => {
      if (!live) return;
      // 项目经理先开待签署的；顾问（等项目经理签的 review 对其无事可做）先开起草中的；其余取第一份
      const order = isMgr ? ["review", "drafting"] : ["drafting", "review"];
      const pick = order.map((st) => p.deliverables.find((d) => d.status === st && !d.dropped)).find(Boolean)
        || p.deliverables.find((d) => !d.dropped) || p.deliverables[0];
      setState({ target: pick ? pick.code : "", error: null });
    }).catch((e) => live && setState({ target: null, error: e }));
    return () => { live = false; };
  }, [code, tick, user?.username]);
  // 六期 A157（CS13、CX18、LD29）：没有交付件或取数失败都留在 /output 页，给空态或错误，不再静默跳 /projects
  if (state.error) return <ProjectLoading code={code} error={state.error} onRetry={() => setTick((t) => t + 1)} />;
  if (state.target === null) return <Loading />;
  if (!state.target) {
    return (
      <EmptyState title="这个项目还没有交付件">立项并生成交付件后，在这里起草、评审和签署。<Link to={`/project/${encodeURIComponent(code)}`}>回驾驶舱</Link></EmptyState>
    );
  }
  return <Navigate to={delivTo(code, state.target)} replace />;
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
          <Route path="/project/:code" element={<WithAdvisor />}>
            <Route index element={<OverviewPage />} />
            {STEP_SEGS.map((seg) => <Route key={seg} path={seg} element={<StepRoute seg={seg} />} />)}
            {Object.entries(LEGACY).map(([from, to]) => <Route key={from} path={from} element={<Legacy to={to} />} />)}
            <Route path="deliverables" element={<DeliverableHome />} />
            <Route path="deliverables/:dcode" element={<DeliverableRedirect />} />
            <Route path="*" element={<NotFound />} />
          </Route>
          <Route path="/chat/:code" element={<ChatRedirect />} />
          <Route path="/advisor" element={<ChatRedirect />} />
          <Route path="/deletions" element={<TabRedirect tab="deletions" />} />
          <Route path="/portfolio" element={<TabRedirect tab="overview" />} />
          <Route path="/indicators" element={<RequirePage page="indicators"><Indicators /></RequirePage>} />
          <Route path="/quality-incidents" element={<RequirePage page="quality"><QualityIncidents /></RequirePage>} />
          <Route path="/kb/intake" element={<KbIntake />} />
          {/* 六期 #1234 K2 ④：单版本审阅、专家认可、槽位认可搬到 /kb/card/version|practice|signoff，旧地址带查询串跳过去 */}
          <Route path="/kb/review" element={<RequirePage page="kbReview"><LegacyKbPage to="version" /></RequirePage>} />
          <Route path="/kb/bench" element={<RequirePage page="kbReview"><LegacyKbPage to="practice" /></RequirePage>} />
          <Route path="/kb/health" element={<KbHealth />} />
          <Route path="/kb/card/:kind" element={<KbCard />} />
          {/* 六期 A141 知识全景替代知识地图（KbMap）、使用统计（KbUsage） */}
          <Route path="/kb/panorama" element={<RequirePage page="panorama"><KbPanorama /></RequirePage>} />
          <Route path="/kb/gaps" element={<RequirePage page="gaps"><KbGaps /></RequirePage>} />
          <Route path="/kb/rules" element={<Navigate to="/settings/rules" replace />} />{/* 六期 C2：规则移到设置 · 规则与阈值 */}
          <Route path="/kb/batches" element={<RequirePage page="kbBatches"><Ops><KbBatches /></Ops></RequirePage>} />
          <Route path="/kb/sources" element={<RequirePage page="kbSources"><Ops><KbSources /></Ops></RequirePage>} />
          <Route path="/kb/poison" element={<RequirePage page="kbPoison"><Ops><KbPoison /></Ops></RequirePage>} />
          <Route path="/kb/ops" element={<Navigate to="/kb/sources" replace />} />
          <Route path="/kb/ops/metrics" element={<RequirePage page="kbMetrics"><Ops><KbOpsMetrics /></Ops></RequirePage>} />
          <Route path="/kb/signoff" element={<RequirePage page="kbReview"><LegacyKbPage to="signoff" /></RequirePage>} />
        </Route>
        <Route path="/system" element={<SystemHub />} />
        <Route path="/settings" element={<PlatformSettings />} />
        <Route path="/settings/rules" element={<RequirePage page="rules"><SettingsRules /></RequirePage>} />
        <Route path="/settings/templates" element={<Navigate to="/settings/rules?tab=tpl" replace />} />   {/* #1150 D20：并入规则与阈值 › 公司模板 */}
        <Route path="/audit" element={<RequirePage page="audit"><AuditTabs><Audit /></AuditTabs></RequirePage>} />
        <Route path="/audit/deletion-records" element={<RequirePage page="audit"><AuditTabs><AuditDeletions /></AuditTabs></RequirePage>} />
        <Route path="/audit/chain" element={<HomeRedirect />} />{/* #1236：只读哈希链页下线；A189（N-10）按角色回首页，审计员落审计日志 */}
        <Route path="/audit/deletions" element={<RequirePage page="audit"><Deletions readOnly /></RequirePage>} />
        <Route path="/admin" element={<Navigate to="/admin/users" replace />} />
        <Route path="/admin/users" element={<RequirePage page="platform"><Admin><Users /></Admin></RequirePage>} />
        <Route path="/admin/models" element={<RequirePage page="platform"><Admin><Models /></Admin></RequirePage>} />
        <Route path="/admin/runtime-config" element={<RequirePage page="platform"><Admin><RuntimeConfig /></Admin></RequirePage>} />
        <Route path="/admin/status" element={<RequirePage page="platform"><Admin><AdminStatus /></Admin></RequirePage>} />
        <Route path="/admin/storage" element={<Navigate to="/admin/status" replace />} />{/* #1236：模板文件与备份并入平台状态 */}
        <Route path={PASSWORD_PATH} element={<Password />} />
        {RETIRED.map((p) => <Route key={p} path={p} element={<HomeRedirect />} />)}
        <Route path="*" element={<NotFound />} />{/* 六期 A189（N-08）：未知地址出 404，不再静默回首页 */}
      </Route>
      </Routes>
  );
}
