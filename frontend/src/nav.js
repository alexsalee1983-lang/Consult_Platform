// 六期 A139 左栏 v3（docs/平台整体设计总成.md 2.1，示意 52）的纯逻辑：五块按角色、账户区菜单、项目面包屑。
// 左栏只是按角色把入口藏起来，路由与后端权限不变。这里不引 auth.jsx，便于 node --test 直接跑。
const has = (user, role) => (user?.roles || []).includes(role);
const BUSINESS = ["consultant", "project_lead", "knowledge_expert", "knowledge_admin"];

// 五块：我的任务 / 我的项目（只有一项，不展开）/ 知识中心 4 项 / 系统（按角色）；第五块账户区见 accountItems
// 知识全景（A141）、缺口与补齐（A138）尚未做，先走占位路由 /kb/panorama、/kb/gaps（App.jsx 转到现有最接近的页）
export function navGroups(user, todo) {
  const business = (user?.roles || []).some((r) => BUSINESS.includes(r));
  const lead = has(user, "project_lead"), admin = has(user, "knowledge_admin"), expert = has(user, "knowledge_expert");
  const kb = [
    { to: "/kb/panorama", icon: "map", label: "知识全景" },
    (lead || admin) && { to: "/kb/health", icon: "pulse", label: "健康总览" },
    (lead || admin || expert) && { to: "/kb/gaps", icon: "gap", label: "缺口与补齐" },
    { to: "/kb/intake", icon: "inbox", label: "投料箱" },
  ].filter(Boolean);
  const sys = [
    lead && { to: "/indicators", icon: "chart", label: "指标看板" },
    lead && { to: "/quality-incidents", icon: "flag", label: "质量事件" },
    admin && { to: "/system", icon: "layers", label: "知识运营" },          // A142 改成来源与采集 · 入库批次 · 投毒处置页签
    has(user, "security_auditor") && { to: "/audit", icon: "audit", label: "审计日志" },
    has(user, "sys_admin") && { to: "/admin/users", icon: "console", label: "平台管理" },   // A142 改成用户 · 模型 · 运行配置页签
  ].filter(Boolean);
  return [
    business && { key: "task", name: "我的任务", icon: "task", items: [{ to: "/my-tasks", icon: "task", label: "我的任务", badge: todo }] },
    (lead || has(user, "consultant")) && { key: "proj", name: "我的项目", icon: "proj", items: [{ to: "/projects", icon: "proj", label: "我的项目" }] },
    business && { key: "kb", name: "知识中心", cap: true, icon: "book", items: kb },
    sys.length > 0 && { key: "sys", name: "系统", cap: true, icon: "server", items: sys },
  ].filter(Boolean);
}

// 六期 A124（示意 54-v4）一图一义：项目栏与账户区的图标也在这里登记，nav.test.js 查全部入口两两不重复
// 交付管理、交付设置是 v4 项目栏下方两项（交付设置即现在的项目“设置”）；交付管理页面上线时用 deliv
export const RAIL_ICONS = { newProject: "plus", cockpit: "dash", kickoff: "doc", survey: "field", manage: "deliv", settings: "sliders" };
export const ACCOUNT_ICON = "gear";

// 底部账户区菜单（与头像菜单同一实现）：按角色显示，最后固定“退出登录”（组件里加）
export function accountItems(user) {
  const lead = has(user, "project_lead");
  return [
    { to: "/settings", label: "个人设置", desc: "口令 · 通知 · 默认首页" },
    lead && { to: "/kb/rules", label: "规则与阈值", desc: "负责人审批" },
    lead && { to: "/deletions", label: "保留期", desc: "到期删除计划与记录" },
  ].filter(Boolean);
}

const PAGES = { "": "项目首页", kickoff: "启动包", input: "输入", requirements: "需求", analysis: "分析", output: "输出",
  pm: "项目管理", settings: "设置", deliverables: "输出" };

// 项目面包屑：我的项目 / 项目代号（旁边放 ⇅）/ 当前页 [/ 交付件]；每段都带地址，最后一段由组件显示为当前页
export function crumbs(pathname) {
  const m = pathname.match(/^\/(project|chat)\/([^/]+)\/?([^/]*)\/?([^/]*)/);
  if (!m) return [];
  let code = m[2];
  try { code = decodeURIComponent(code); } catch { /* 非法编码照原样 */ }
  const base = `/project/${encodeURIComponent(code)}`;
  const out = [{ label: "我的项目", to: "/projects" }, { label: code, to: base, project: true }];
  if (m[1] === "chat") return [...out, { label: "顾问对话", to: `/chat/${encodeURIComponent(code)}` }];
  const seg = m[3] in PAGES ? m[3] : "";
  if (seg === "deliverables") {
    out.push({ label: "输出", to: `${base}/output` });
    if (m[4]) out.push({ label: decodeURIComponent(m[4]), to: `${base}/deliverables/${m[4]}` });
    return out;
  }
  return [...out, { label: PAGES[seg], to: seg ? `${base}/${seg}` : base }];
}
