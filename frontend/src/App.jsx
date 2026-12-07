import { useEffect, useState } from "react";
import { Navigate, Outlet, Route, Routes, useLocation, useParams, useSearchParams } from "react-router";
import { api } from "./api.js";
import { HomeRedirect, PASSWORD_PATH, RequireAuditor, RequireAuth, RequireBusiness, RequireKnowledge, RequireLead, RequireSysAdmin } from "./auth.jsx";
import { Loading } from "./components/common.jsx";
import FrameBar from "./components/FrameBar.jsx";
import Sidebar from "./components/Sidebar.jsx";
import AdvisorDrawer from "./components/AdvisorDrawer.jsx";
import Audit from "./pages/Audit.jsx";
import Chat from "./pages/Chat.jsx";
import Deletions from "./pages/Deletions.jsx";
import Portfolio from "./pages/Portfolio.jsx";
import Indicators from "./pages/Indicators.jsx";
import QualityIncidents from "./pages/QualityIncidents.jsx";
import MyTasks from "./pages/MyTasks.jsx";
import ExpertBench from "./pages/ExpertBench.jsx";
import Deliverable from "./pages/Deliverable.jsx";
import KbBatches from "./pages/KbBatches.jsx";
import KbIntake from "./pages/KbIntake.jsx";
import KbHealth from "./pages/KbHealth.jsx";
import KbRules from "./pages/KbRules.jsx";
import SystemHub from "./pages/SystemHub.jsx";
import PlatformSettings from "./pages/Settings.jsx";
import KbReview from "./pages/KbReview.jsx";
import KbSources from "./pages/KbSources.jsx";
import KbPoison from "./pages/KbPoison.jsx";
import KbSignoff from "./pages/KbSignoff.jsx";
import KbExtraction from "./pages/KbExtraction.jsx";
import Login from "./pages/Login.jsx";
import Overview from "./pages/Overview.jsx";
import Password from "./pages/Password.jsx";
import Projects from "./pages/Projects.jsx";
import { AnalysisPage, ClosePage, DmTabs, InputPage, OutputPage, PmPage, ProjectLayout, RequirementsPage, SettingsPage, StepPending, SurveyFull } from "./pages/ProjectPages.jsx";
import { DM_TABS, LEGACY, MANAGE, NODES } from "./cockpit/navTree.js";
import KickoffPack from "./components/KickoffPack.jsx";
import Models from "./pages/Models.jsx";
import RuntimeConfig from "./pages/RuntimeConfig.jsx";
import Users from "./pages/Users.jsx";

// 统一外框（六期 A127 补 X15）：顶栏（品牌、面包屑、全局搜索、头像）+ 左栏一栏到底（项目外一级模块，进项目切项目上下文）
function Shell() {
  return (
    <RequireAuth>
      <FrameBar />
      <div className="layout">
        <Sidebar />
        <main className="content"><Outlet /></main>
      </div>
    </RequireAuth>
  );
}

// 业务页面：只有业务角色能看（三权分立）。五期 A63：每页右侧一个顾问对话入口；项目里的由 WithAdvisor 带项目，
// 其余页为公司知识问答（全屏对话页本身不再挂入口）
function Business() {
  const { pathname } = useLocation();
  const outside = !/^\/(project|chat|advisor)(\/|$)/.test(pathname);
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
const Input = withCode(InputPage), Requirements = withCode(RequirementsPage), Analysis = withCode(AnalysisPage), Output = withCode(OutputPage),
  Settings = withCode(SettingsPage), SurveyPage = withCode(SurveyFull), Pm = withCode(PmPage), Kickoff = withCode(KickoffPack), Close = withCode(ClosePage);

// 六期 A127：左栏工序树每个子项一条路由。已有页面先挂到最贴近的子项，其余子项的页面由 A128 起陆续上线，暂显“待上线”
const STEP_PAGES = { "n1-mat": Kickoff, "n1-meet": Requirements, "n2-prep": Input, "n3-facts": Analysis, "n5-close": Close, docs: Output, plan: Pm, settings: Settings };
const STEP_SEGS = [...new Set([...Object.values(NODES).flat().flatMap((n) => n[2].map((k) => k[0])), ...MANAGE.map((m) => m[0]), ...DM_TABS.map((m) => m[0])])];
const Pending = withCode(StepPending);
// 交付管理四页签（示意 54 v4）共用一条页签条
const DM_SEGS = new Set(DM_TABS.map((m) => m[0]));
function StepRoute({ seg }) {
  const { code } = useParams();
  const Page = STEP_PAGES[seg] || Pending;
  return DM_SEGS.has(seg) ? <DmTabs code={code}><Page /></DmTabs> : <Page />;
}

// 四期交付链的旧路由（任务箱、通知里存的链接）转到新路由，保留 ?筛选 与 #锚点
function Legacy({ to }) {
  const { code } = useParams();
  const { search, hash } = useLocation();
  return <Navigate to={`/project/${encodeURIComponent(code)}/${to}${search}${hash}`} replace />;
}

function DeliverablePage() {
  const { code, dcode } = useParams();
  return <Deliverable code={code} dcode={dcode} />;
}

// 侧栏“交付件”入口（原名“交付件审阅”，负责人 2026-11-26 同意改名：页面已含起草、评审、签署、客户确认四模式）：先打开待签署的，其次起草中的，否则 D1
function DeliverableHome() {
  const { code } = useParams();
  const [target, setTarget] = useState(null);
  useEffect(() => {
    api.project(code).then((p) => {
      const pick = ["review", "drafting"].map((st) => p.deliverables.find((d) => d.status === st)).find(Boolean)
        || p.deliverables[0];
      setTarget(pick ? pick.code : "");
    }).catch(() => setTarget(""));
  }, [code]);
  if (target === null) return <Loading />;
  if (!target) return <Navigate to="/projects" replace />;
  return <Navigate to={`/project/${encodeURIComponent(code)}/deliverables/${target}`} replace />;
}

// 四期 A41：顾问对话抽屉挂在驾驶舱外层，各页共用，切页不换会话
function WithAdvisor() {
  const { code } = useParams();
  return <><ProjectLayout /><AdvisorDrawer code={code} /></>;
}

function ChatPage() {
  const { code } = useParams();
  return <Chat code={code} />;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/project/:code/survey" element={<RequireAuth><RequireBusiness><SurveyPage /></RequireBusiness></RequireAuth>} />
      <Route element={<Shell />}>
        <Route index element={<HomeRedirect />} />
        <Route element={<Business />}>
          <Route path="/workbench" element={<Navigate to="/my-tasks" replace />} />
          <Route path="/my-tasks" element={<MyTasks />} />
          <Route path="/projects" element={<Projects />} />
          <Route path="/project/:code" element={<WithAdvisor />}>
            <Route index element={<OverviewPage />} />
            {STEP_SEGS.map((seg) => <Route key={seg} path={seg} element={<StepRoute seg={seg} />} />)}
            {Object.entries(LEGACY).map(([from, to]) => <Route key={from} path={from} element={<Legacy to={to} />} />)}
            <Route path="deliverables" element={<DeliverableHome />} />
            <Route path="deliverables/:dcode" element={<DeliverablePage />} />
          </Route>
          <Route path="/chat/:code" element={<ChatPage />} />
          <Route path="/advisor" element={<Chat />} />
          <Route path="/deletions" element={<RequireLead><Deletions /></RequireLead>} />
          <Route path="/portfolio" element={<RequireLead><Portfolio /></RequireLead>} />
          <Route path="/indicators" element={<RequireLead><Indicators /></RequireLead>} />
          <Route path="/quality-incidents" element={<RequireLead><QualityIncidents /></RequireLead>} />
          <Route path="/kb/search" element={<Navigate to="/advisor" replace />} />{/* 五期 A64：知识检索页去掉，依据原文卡进顾问对话 */}
          <Route path="/kb/intake" element={<KbIntake />} />
          <Route path="/kb/review" element={<RequireKnowledge><KbReview /></RequireKnowledge>} />
          <Route path="/kb/bench" element={<RequireKnowledge><ExpertBench /></RequireKnowledge>} />
          <Route path="/kb/health" element={<KbHealth />} />
          <Route path="/kb/rules" element={<RequireLead><KbRules /></RequireLead>} />
          <Route path="/kb/map" element={<Navigate to="/kb/health?tab=stock" replace />} />
          <Route path="/kb/batches" element={<KbBatches />} />
          <Route path="/kb/readiness" element={<Navigate to="/kb/health" replace />} />
          <Route path="/kb/usage" element={<Navigate to="/kb/health?tab=usage" replace />} />
          <Route path="/kb/sources" element={<RequireKnowledge><KbSources /></RequireKnowledge>} />
          <Route path="/kb/poison" element={<KbPoison />} />
          <Route path="/kb/signoff" element={<RequireKnowledge><KbSignoff /></RequireKnowledge>} />
          <Route path="/kb/extraction" element={<RequireKnowledge><KbExtraction /></RequireKnowledge>} />
        </Route>
        <Route path="/system" element={<SystemHub />} />
        <Route path="/settings" element={<PlatformSettings />} />
        <Route path="/audit" element={<RequireAuditor><Audit /></RequireAuditor>} />
        <Route path="/admin/users" element={<RequireSysAdmin><Users /></RequireSysAdmin>} />
        <Route path="/admin/models" element={<RequireSysAdmin><Models /></RequireSysAdmin>} />
        <Route path="/admin/runtime-config" element={<RequireSysAdmin><RuntimeConfig /></RequireSysAdmin>} />
        <Route path={PASSWORD_PATH} element={<Password />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
