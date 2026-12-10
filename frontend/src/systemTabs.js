// 六期 A142（#952 第一节 4、示意 54-v4 系统›知识运营 / 平台管理）：取消“运行与审计”中转页，
// 系统块按角色直达；知识运营、平台管理各一页四页签。页签复用原有页面，原地址照旧可开（任务卡链接不断），
// 只是外面多一排页签；路由与后端权限不变，每个页签按角色显示。
const has = (u, r) => (u?.roles || []).includes(r);
const knowledge = (u) => has(u, "knowledge_expert") || has(u, "knowledge_admin");
const poisonViewer = (u) => has(u, "knowledge_admin") || has(u, "project_lead");

export const KB_OPS_TABS = [
  { to: "/kb/sources", label: "来源与采集", show: knowledge },
  { to: "/kb/batches", label: "入库批次", show: (u) => has(u, "knowledge_admin") },   // 采集批次也在这里
  { to: "/kb/poison", label: "投毒处置", show: poisonViewer },
  { to: "/kb/poison", label: "报告疑似投毒", show: (u) => knowledge(u) && !poisonViewer(u) },
  { to: "/kb/ops/metrics", label: "运营指标", show: (u) => has(u, "knowledge_admin") },   // 护栏抽检不通过率在这里
];

export const ADMIN_TABS = [
  { to: "/admin/users", label: "用户与权限", show: (u) => has(u, "sys_admin") },
  { to: "/admin/models", label: "模型与网关", show: (u) => has(u, "sys_admin") },
  { to: "/admin/runtime-config", label: "运行配置", show: (u) => has(u, "sys_admin") },
  { to: "/admin/status", label: "运行状况", show: (u) => has(u, "sys_admin") },
  { to: "/admin/storage", label: "模板文件与备份", show: (u) => has(u, "sys_admin") },   // #1152 D39
];

// #1152 D38（54-v4 审计日志两页签）：删除记录（A151 只读）从左栏收进审计日志页签，原地址照旧
export const AUDIT_TABS = [
  { to: "/audit", label: "审计日志", show: (u) => has(u, "security_auditor") },
  { to: "/audit/deletion-records", label: "删除记录", show: (u) => has(u, "security_auditor") },
];

export const tabsFor = (tabs, user) => tabs.filter((t) => t.show(user));

// 系统块各角色的入口（左栏只藏入口，路由权限不变）
export const SYSTEM_PAGES = [
  { to: "/indicators", label: "指标看板", show: (u) => has(u, "project_lead") },
  { to: "/quality-incidents", label: "质量事件", show: (u) => has(u, "project_lead") },
  { to: "/kb/sources", label: "知识运营", show: (u) => has(u, "knowledge_admin") },
  { to: "/audit", label: "审计日志", show: (u) => has(u, "security_auditor") },
  // 六期 A166：安全审计员只读资料删除（份数、确认人、确认书编号），不能确认
  { to: "/audit/deletions", label: "资料删除（只读）", show: (u) => has(u, "security_auditor") },
  { to: "/admin/users", label: "平台管理", show: (u) => has(u, "sys_admin") },
];

export const systemPagesFor = (user) => tabsFor(SYSTEM_PAGES, user);

// 旧地址 /system 跳到该角色系统块的第一页；没有系统页的回首页
export const systemHome = (user) => systemPagesFor(user)[0]?.to || "/";
