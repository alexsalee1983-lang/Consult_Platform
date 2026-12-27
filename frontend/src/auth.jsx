import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { Link, Navigate, useLocation } from "react-router";
import { api, clearCache, setCsrfToken, setUnauthorizedHandler } from "./api.js";
import ReloginDialog from "./components/ReloginDialog.jsx";
import { clearAllLocalDrafts, clearDirty } from "./resilience.js";
import { canSee } from "./visibility.js";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  // status: loading 检查中 / anon 未登录 / authed 已登录
  const [state, setState] = useState({ status: "loading", user: null });

  const signedIn = useCallback((me) => {
    setCsrfToken(me.csrf_token, me.username);
    setState({ status: "authed", user: {
      username: me.username, displayName: me.display_name, roles: me.roles || [],
      mustChangePassword: Boolean(me.must_change_password),
      passwordExpired: Boolean(me.password_expired),
      prefs: me.prefs || null,
      managesProjects: Boolean(me.manages_projects),   // 六期 A170：任一项目的项目经理（规则与阈值只读）
    } });
  }, []);

  const signedOut = useCallback(() => {
    setCsrfToken("");
    clearCache();   // A250：上次响应缓存只给本人用，退出即清
    setState({ status: "anon", user: null });
  }, []);

  // 六期 A184（BS01）：已登录时接口返回 401（会话超时等）不整页跳登录，弹层重新登录；并发的 401 共用同一个弹层，
  // 登录成功后各自重放原请求。未登录（首次检查）照旧回登录页。
  const stateRef = useRef(state);
  stateRef.current = state;
  const pending = useRef(null);   // {promise, resolve}
  const [reauth, setReauth] = useState(false);
  const settle = useCallback((ok) => {
    const p = pending.current;
    pending.current = null;
    setReauth(false);
    p?.resolve(ok);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      if (stateRef.current.status !== "authed") { signedOut(); return Promise.resolve(false); }
      if (!pending.current) {
        let resolve;
        const promise = new Promise((r) => { resolve = r; });
        pending.current = { promise, resolve };
        setReauth(true);
      }
      return pending.current.promise;
    });
    api.me().then(signedIn).catch(signedOut);
  }, [signedIn, signedOut]);

  const value = useMemo(() => ({
    ...state,
    login: async (username, password, totp) => signedIn(await api.login(username, password, totp)),
    // 改口令后服务端换了新会话，用返回的 me 刷新 CSRF 令牌和“须改口令”状态
    changePassword: async (oldPassword, newPassword) => signedIn(await api.changePassword(oldPassword, newPassword)),
    refresh: () => api.me().then(signedIn),   // 取数失败后的重试（个人设置偏好等）
    savePrefs: async (prefs) => signedIn(await api.savePrefs(prefs)),   // 六期 C3
    logout: async () => {
      // 主动退出：清掉本机草稿与未保存登记（共用电脑不留稿）
      try { await api.logout(); } finally { clearAllLocalDrafts(); clearDirty(); signedOut(); }
    },
  }), [state, signedIn, signedOut]);

  const relogin = async (username, password, totp) => {
    signedIn(await api.login(username, password, totp));
    settle(true);
  };
  const quit = () => { settle(false); signedOut(); };

  return (
    <AuthContext.Provider value={value}>
      {children}
      {reauth && state.user && <ReloginDialog username={state.user.username} onLogin={relogin} onQuit={quit} />}
    </AuthContext.Provider>
  );
}

export function useAuth() {
  return useContext(AuthContext);
}

// 与后端 app/core/permissions.py 一致
export const ROLE_NAMES = {
  consultant: "顾问", project_lead: "业务负责人", knowledge_expert: "知识专家",
  knowledge_admin: "知识管理员", sys_admin: "系统管理员", security_auditor: "安全审计员",
};
const BUSINESS_ROLES = ["consultant", "project_lead", "knowledge_expert", "knowledge_admin"];

export function hasBusinessRole(user) {
  return (user?.roles || []).some((r) => BUSINESS_ROLES.includes(r));
}

export function isAuditor(user) {
  return (user?.roles || []).includes("security_auditor");
}

export function hasRole(user, role) {
  return (user?.roles || []).includes(role);
}

// 知识专家、知识管理员：能进知识中心（健康总览、投料箱），能编辑和认可知识条目
export function isKnowledge(user) {
  return hasRole(user, "knowledge_expert") || hasRole(user, "knowledge_admin");
}

export function isSysAdmin(user) {
  return (user?.roles || []).includes("sys_admin");
}

// 登录后的首页：审计员去审计日志，系统管理员去用户与权限，其他人去我的任务（原工作台已并入）
// 六期 C3：业务角色可在个人设置里选默认首页（只列本人能进的页，后端校验）
export const HOME_PATHS = { "my-tasks": "/my-tasks", projects: "/projects", "kb-health": "/kb/health", "kb-intake": "/kb/intake" };

export function homePath(user) {
  if (isAuditor(user)) return "/audit";
  if (isSysAdmin(user)) return "/my-tasks";   // #968：系统管理员首页是我的任务（只有例外卡）
  const p = user?.prefs;
  if (p && p.home_options?.some((o) => o.key === p.home_page)) return HOME_PATHS[p.home_page] || "/my-tasks";
  return "/my-tasks";
}

// 登录前想去的页面，新登录的账号有权限才回去，否则去首页（同一浏览器换了不同角色的账号时）
function allowedFor(path, user) {
  if (path.startsWith("/audit")) return isAuditor(user);
  if (path.startsWith("/admin")) return isSysAdmin(user);
  if (/^\/(projects|project\/|chat\/|kb\/)/.test(path)) return hasBusinessRole(user);
  return true;
}

// 左栏一级入口：只是它们说明用户是“正常登录”，进首页；具体对象页（带 id、query、子路径）才是“链接”，回原页面
export const FIRST_LEVEL_PATHS = new Set([
  "/", "/login", "/my-tasks", "/projects", "/kb", "/kb/intake", "/kb/health", "/kb/panorama", "/kb/gaps",
  "/indicators", "/quality-incidents",
]);

// 登录成功后去哪：正常登录 → 首页；链接且有权限 → 原页面；无权限或非站内路径 → 首页
export function loginLanding(from, user) {
  const home = homePath(user);
  if (typeof from !== "string" || !from.startsWith("/") || from.startsWith("//") || from.includes("\\")) return home;
  const deep = /[?#]/.test(from);   // 带 query 或 hash：具体对象页，不算一级入口
  const path = from.split(/[?#]/)[0].replace(/(.)\/+$/, "$1");
  if (!deep && FIRST_LEVEL_PATHS.has(path)) return home;
  return allowedFor(path, user) ? from : home;
}

export function HomeRedirect() {
  const { user } = useAuth();
  return <Navigate to={homePath(user)} replace />;
}

// 六期 A189（N-09）：全平台唯一的无权限面板。路由守卫、页面内 403 都用它，带“回首页”出口（按角色首页，
// 首页就是本页时不给，免得原地打转）。看不到的原因写在 title，去处写在 children。
export function NoPermission({ title, children, label = "无权限" }) {
  const { user } = useAuth() || {};
  const { pathname } = useLocation();
  const home = homePath(user);
  return <ErrorPage code="403" label={label} title={title} home={home !== pathname ? home : null}>{children}</ErrorPage>;
}

// issue 2009（60-v10 404/403 屏）：整页居中大号代码 + 标题 + 一句说明 + 主按钮“回首页”
function ErrorPage({ code, label, title, home, children }) {
  return (
    <section className="errp" aria-label={label}>
      <div>
        <div className="code">{code}</div>
        <h1 className="h1">{title}</h1>
        {children ? <p>{children}</p> : null}
        {home && <Link to={home} className="u-btn pri">回首页</Link>}
      </div>
    </section>
  );
}

// 六期 A170 / A189：路由守卫只有这一个，按 visibility.js 的页面键判断；看不到的给统一无权限页（后端照样 403/404）
const PAGE_DENY = {
  gaps: ["只有知识专家、知识管理员、业务负责人能看缺口与补齐", "顾问在立项预检里看本项目相关的缺口；健康总览所有业务角色都能只读。"],
  rules: ["只有业务负责人、知识管理员和项目经理能看规则与阈值", "项目经理只读；知识管理员提议、业务负责人审批。"],
  indicators: ["只有业务负责人能看指标看板", "项目上的事在“我的项目”和“我的任务”里处理。"],
  quality: ["只有业务负责人能看质量事件台账", "发现 AI 质量问题，在项目里登记，负责人会收到。"],
  kbReview: ["只有知识专家、知识管理员能使用这个页面", "顾问可以在“投料箱”提交资料，在顾问对话里问公司知识（答案带依据原文卡）。"],
  kbSources: ["只有知识专家、知识管理员能使用这个页面", "顾问可以在“投料箱”提交资料。"],
  kbBatches: ["只有知识管理员能使用入库批次", "导入后需要知识专家认可的条目会出现在他们的“我的任务”里。"],
  kbPoison: ["只有知识管理员、业务负责人能处置投毒", "知识专家可以在这里报告疑似投毒；顾问发现可疑内容请在顾问对话里反馈。"],
  kbMetrics: ["只有知识管理员能看运营指标", ""],
  platform: ["只有系统管理员能管理账号和角色", "需要开通账号、调整角色或重置口令，请联系系统管理员。"],
  audit: ["只有安全审计员能查看审计日志", "审计员由单独任命，在服务器上授予。"],
};

export function RequirePage({ page, children }) {
  const { user } = useAuth();
  if (canSee(user, page)) return children;
  const [title, hint] = PAGE_DENY[page] || ["这个角色看不到本页", ""];
  return <NoPermission title={title}>{hint}</NoPermission>;
}

// 业务页面：系统管理员、安全审计员、未分配角色的账号看到说明，而不是报错
export function RequireBusiness({ children }) {
  const { user } = useAuth();
  const { pathname } = useLocation();
  if (hasBusinessRole(user)) return children;
  // 54-v4 P21（#962）：审计员没有“我的任务”，给按页名的无权限页，出口是审计日志（审计员首页）
  if (isAuditor(user) && pathname === "/my-tasks") return (
    <NoPermission title="我的任务">
      这个角色看不到本页（《平台整体设计总成》2.1 左栏按角色）。安全审计员不承接业务任务，审计事项在“审计日志”里查看。
    </NoPermission>
  );
  const roles = (user?.roles || []).map((r) => ROLE_NAMES[r] || r).join("、");
  return (
    <NoPermission title="没有业务数据访问权限" label="无业务权限">
      {roles
        ? `你的账号是${roles}。按三权分立要求，系统管理员和安全审计员看不到项目、对话等业务数据。`
        : "你的账号还没有分配角色，请联系系统管理员。"}
      {isSysAdmin(user) ? "请在“用户与权限”页管理账号。" : ""}
    </NoPermission>
  );
}

// 六期 A189（N-08）：未知地址出 404，不再静默回首页
export function NotFound() {
  const { user } = useAuth() || {};   // issue 1858：表外旧地址单测不挂登录上下文也能渲染
  // issue 2009：文案按 v10，不区分“项目不存在”和“不是成员”，不泄露项目是否存在（红线 6）
  return <ErrorPage code="404" label="找不到页面" title="找不到这个页面" home={homePath(user)}>项目不存在，或你不是这个项目的成员。</ErrorPage>;
}

export const PASSWORD_PATH = "/account/password";

export function RequireAuth({ children }) {
  const { status, user } = useAuth();
  const location = useLocation();
  if (status === "loading") return <div className="pnl pad sub m14">正在检查登录状态……</div>;
  if (status === "anon") return <Navigate to="/login" replace state={{ from: location.pathname + location.search + location.hash }} />;
  // 初始口令或被重置的口令：先改口令，其他接口服务端也会拒绝
  if (user?.mustChangePassword && location.pathname !== PASSWORD_PATH) return <Navigate to={PASSWORD_PATH} replace />;
  return children;
}
