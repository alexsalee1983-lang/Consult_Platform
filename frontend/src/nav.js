// 六期 A139 左栏 v3（docs/平台整体设计总成.md 2.1，示意 52）的纯逻辑：五块按角色、账户区菜单、项目面包屑。
// 左栏只是按角色把入口藏起来，路由与后端权限不变。这里不引 auth.jsx，便于 node --test 直接跑。
import { LEGACY, stepName } from "./cockpit/navTree.js";
import { delivName } from "./delivNames.js";
import { ADMIN_TABS, AUDIT_TABS, KB_OPS_TABS } from "./systemTabs.js";
import { access, canSee } from "./visibility.js";
const has = (user, role) => (user?.roles || []).includes(role);

// 五块：我的任务 / 我的项目（只有一项，不展开）/ 知识中心 4 项 / 系统（按角色）；第五块账户区见 accountItems
// 谁能看到哪一项统一查 visibility.js（六期 A170，54-v4）；知识全景见 KbPanorama（A141）
// #1198：页签页的左栏项带 match（各页签地址），进第二个及以后页签时左栏仍高亮；qualityOpen 是质量事件未关闭数（总成 v2 角标）
const tabPaths = (tabs) => [...new Set(tabs.map((t) => t.to))];
export function navGroups(user, todo, qualityOpen = 0) {
  const kb = [
    canSee(user, "panorama") && { to: "/kb/panorama", icon: "map", label: "知识全景" },
    canSee(user, "health") && { to: "/kb/health", icon: "pulse", label: "健康总览" },
    canSee(user, "gaps") && { to: "/kb/gaps", icon: "gap", label: "缺口与补齐" },
    canSee(user, "intake") && { to: "/kb/intake", icon: "inbox", label: "投料箱" },
  ].filter(Boolean);
  const sys = [
    canSee(user, "indicators") && { to: "/indicators", icon: "chart", label: "指标看板" },
    canSee(user, "quality") && { to: "/quality-incidents", icon: "flag", label: "质量事件", badge: qualityOpen || 0 },
    canSee(user, "kbOps") && { to: "/kb/sources", icon: "layers", label: "知识运营", match: tabPaths(KB_OPS_TABS) },          // A142 改成来源与采集 · 入库批次 · 投毒处置页签
    canSee(user, "audit") && { to: "/audit", icon: "audit", label: "审计日志", match: tabPaths(AUDIT_TABS) },
    has(user, "security_auditor") && canSee(user, "deletions") && { to: "/audit/deletions", icon: "trash", label: "资料删除（只读）" },
    canSee(user, "platform") && { to: "/admin/users", icon: "console", label: "平台管理", match: tabPaths(ADMIN_TABS) },   // A142 改成用户 · 模型 · 运行配置页签
  ].filter(Boolean);
  return [
    canSee(user, "tasks") && { key: "task", name: "我的任务", icon: "task", items: [{ to: "/my-tasks", icon: "task", label: "我的任务", badge: todo?.push || 0,
      hint: todo?.digest ? `其余 ${todo.digest} 件进每日汇总（08:30）` : "" }] },
    canSee(user, "projects") && { key: "proj", name: "我的项目", icon: "proj", items: [{ to: "/projects", icon: "proj", label: "我的项目" }] },
    kb.length > 0 && { key: "kb", name: "知识中心", cap: true, icon: "book", items: kb },
    sys.length > 0 && { key: "sys", name: "系统", cap: true, icon: "server", items: sys },
  ].filter(Boolean);
}

// 左栏项是否算当前页：本项地址或其页签地址（含下级路径）；给了全部左栏项 all 时只认匹配最长的一项
// （如 /audit/deletions 只高亮“资料删除（只读）”，不连带“审计日志”）
const hit = (it, pathname) => Math.max(0, ...[it.to, ...(it.match || [])]
  .filter((p) => pathname === p || pathname.startsWith(`${p}/`)).map((p) => p.length));
export function navActive(it, pathname, all = []) {
  const n = hit(it, pathname);
  return n > 0 && all.every((o) => o === it || hit(o, pathname) <= n);
}

// 六期 A124（示意 54-v4）一图一义：项目栏与账户区的图标也在这里登记，nav.test.js 查全部入口两两不重复
// 交付管理、交付设置是 v4 项目栏下方两项（交付设置即现在的项目“设置”）；交付管理页面上线时用 deliv
export const RAIL_ICONS = { newProject: "plus", cockpit: "dash", kickoff: "doc", survey: "field", manage: "deliv", settings: "sliders" };
export const ACCOUNT_ICON = "gear";

// 底部账户区菜单（设置入口只在这里，总成 2.3）：按角色显示，最后固定“帮助与快捷键”“退出登录”（组件里加）
// 六期 A136：规则与阈值直达知识规则页签；保留期跳 规则与阈值›交付规则（项目经理只读、业务负责人审批，知识管理员不显示）
const RULE_DESC = { approve: "负责人审批", propose: "管理员提议", read: "只读" };
export function accountItems(user) {
  const rules = access(user, "rules");
  return [
    { to: "/settings", label: "个人设置", desc: "口令 · 通知 · 默认首页" },
    rules && { to: "/settings/rules?tab=kb", label: "规则与阈值", desc: RULE_DESC[rules] },
    (rules === "approve" || rules === "read") && { to: "/settings/rules?tab=dlv", label: "保留期", desc: `交付规则 · ${rules === "approve" ? "审批" : "只读"}` },
  ].filter(Boolean);
}

// 旧路由段（四期交付链，App.jsx 转到工序树新段）按新段显示（去老代码⑥，issue 924）
const PAGES = { "": "驾驶舱", settings: "交付设置" };

// 项目面包屑：我的项目 / 项目代号（旁边放 ⇅）/ 当前页 [/ 交付件]；每段都带地址，最后一段由组件显示为当前页
// 六期 A127：工序树子项写“节点 › 子项”，交付件算“交付管理 › 交付件”；不显示节点编号与 D1～D8（示意 54 v4）
export function crumbs(pathname) {
  const m = pathname.match(/^\/(project|chat)\/([^/]+)\/?([^/]*)\/?([^/]*)/);
  if (!m) return [];
  let code = m[2];
  try { code = decodeURIComponent(code); } catch { /* 非法编码照原样 */ }
  const base = `/project/${encodeURIComponent(code)}`;
  const out = [{ label: "我的项目", to: "/projects" }, { label: code, to: base, project: true }];
  if (m[1] === "chat") return [...out, { label: "顾问对话", to: `/chat/${encodeURIComponent(code)}` }];
  const seg = LEGACY[m[3]] || m[3];
  if (seg === "deliverables") {
    out.push({ label: "交付管理 › 交付件", to: `${base}/docs` });
    if (m[4]) out.push({ label: delivName(decodeURIComponent(m[4])), to: `${base}/deliverables/${m[4]}` });
    return out;
  }
  const label = stepName(seg) || PAGES[seg] || PAGES[""];
  return [...out, { label, to: seg && label !== PAGES[""] ? `${base}/${seg}` : base }];
}

// 本人可进的模块页（全局搜索用）：左栏五块的入口 + 顾问对话 + 账户区设置
export function modulePages(user) {
  return [
    ...navGroups(user, null).flatMap((g) => g.items.map(({ to, label }) => ({ to, label }))),
    ...(canSee(user, "intake") ? [{ to: "/advisor", label: "顾问对话" }] : []),   // 业务角色
    ...accountItems(user).map(({ to, label }) => ({ to, label })),
  ];
}
