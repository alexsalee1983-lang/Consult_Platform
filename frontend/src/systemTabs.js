// 六期 A142（#952 第一节 4、示意 54-v4 系统›知识运营 / 平台管理）：取消“运行与审计”中转页，
// 系统块按角色直达；知识运营、平台管理各一页四页签。页签复用原有页面，原地址照旧可开（任务卡链接不断），
// 只是外面多一排页签；路由与后端权限不变，每个页签按角色显示。
// 六期 A189：谁能看到哪个页签统一查 visibility.js（与路由守卫同一张表）
import { access, canSee } from "./visibility.js";
const see = (key) => (u) => canSee(u, key);

export const KB_OPS_TABS = [
  { to: "/kb/batches", label: "入库批次", show: see("kbBatches") },   // 采集批次也在这里；#1586 总成 v3.5 6.0：默认页签
  { to: "/kb/sources", label: "来源与采集", show: see("kbSources") },
  { to: "/kb/sources#packs", label: "下发包", show: see("kbSources") },   // #2036 v10 页签；下发包表在来源与采集页，无独立路由
  { to: "/kb/poison", label: "投毒处置", show: (u) => access(u, "kbPoison") === "edit" },
  { to: "/kb/poison", label: "报告疑似投毒", show: (u) => access(u, "kbPoison") === "report" },
  { to: "/kb/ops/metrics", label: "运营指标", show: see("kbMetrics") },   // 护栏抽检不通过率在这里
];

export const ADMIN_TABS = [
  { to: "/admin/users", label: "用户与权限", show: see("platform") },
  { to: "/admin/models", label: "模型与网关", show: see("platform") },
  { to: "/admin/runtime-config", label: "运行配置", show: see("platform") },
  { to: "/admin/status", label: "运行状况", badge: "alerts", show: see("platform") },
];

// #1152 D38（54-v4 审计日志两页签）：删除记录（A151 只读）从左栏收进审计日志页签，原地址照旧
export const AUDIT_TABS = [
  { to: "/audit", label: "审计日志", show: see("audit") },
  { to: "/audit/deletion-records", label: "删除记录", show: see("audit") },
];

export const tabsFor = (tabs, user) => tabs.filter((t) => t.show(user));

// 系统块各角色的入口（左栏只藏入口，路由权限不变）
export const SYSTEM_PAGES = [
  { to: "/indicators", label: "指标看板", show: see("indicators") },
  { to: "/quality-incidents", label: "质量事件", show: see("quality") },
  { to: "/kb/sources", label: "知识运营", show: see("kbOps") },
  { to: "/audit", label: "审计日志", show: see("audit") },
  // 六期 A166：安全审计员只读资料删除（份数、确认人、确认书编号），不能确认
  { to: "/audit/deletions", label: "资料删除（只读）", show: see("audit") },
  { to: "/admin/users", label: "平台管理", show: see("platform") },
];

// #1586：知识运营进第一个看得到的页签（知识管理员 = 入库批次；看不到批次的知识专家 = 来源与采集）
export const kbOpsHome = (user) => tabsFor(KB_OPS_TABS, user)[0]?.to || "/kb/sources";
export const systemPagesFor = (user) => tabsFor(SYSTEM_PAGES, user).map((p) => (p.label === "知识运营" ? { ...p, to: kbOpsHome(user) } : p));

// 旧地址 /system 跳到该角色系统块的第一页；没有系统页的回首页
export const systemHome = (user) => systemPagesFor(user)[0]?.to || "/";
