// 四期 A41（docs/交付链输入输出方案.md 8.1“顾问入口收敛”）：驾驶舱右侧抽屉的纯逻辑。
// 当前页标签随消息发给后端（POST .../messages 的 page，只拼进本轮发给模型的内容，不存）；
// 后端只收单行短标签（字母数字汉字、空格、/ · ～ -，≤40 字），这里先按同一规则清洗。
// 六期 A127：页标签随左栏工序树（节点 · 子项 / 项目管理 · 页）；旧交付链路由按转到的新段取名
import { LEGACY, stepName } from "./cockpit/navTree.js";

const label = (seg) => (seg === "" ? "项目主页" : seg === "deliverables" ? "项目管理 · 交付件" : stepName(LEGACY[seg] || seg, undefined, " · ") || "项目主页");
const MAX = 40;
const clean = (s) => (s || "").replace(/[^\p{L}\p{N}_ /·～-]/gu, "").replace(/\s+/g, " ").trim();

// 项目左栏“对话”入口打开本页右侧顾问对话抽屉（X15）
export const ADVISOR_OPEN = "advisor:open";

export function pageContext(pathname, title = "") {
  const [, , , seg = "", sub = ""] = pathname.split("/");
  const page = label(seg);
  let dcode = "";
  try { dcode = decodeURIComponent(sub); } catch { /* 非法编码不带 */ }
  if (seg !== "deliverables" || !/^[A-Za-z0-9_-]{1,12}$/.test(dcode)) return page;
  return `${page} / ${dcode} ${clean(title)}`.trim().slice(0, MAX).trim();
}

// 同一项目同一会话：沿用我在本项目最近一次对话（列表已按更新时间倒序），没有就发第一条时新建。
// 五期 A63：不选 Agent，由平台按页路由，所以不再按 Agent 代号挑对话。
export function pickConversation(convs) {
  return (convs || [])[0] || null;
}

// 抽屉“展开全屏”：项目里到该项目的全屏对话（带当前会话），不在项目里到公司知识问答
export function advisorFullPath(code, convId) {
  if (!code) return "/advisor";
  return `/chat/${encodeURIComponent(code)}${convId ? `?c=${convId}` : ""}`;
}

// “待我处理”：复用“我的任务”（确认卡、待签署、自评等合一，已按影响排好），只留本项目；卡在别人手里的排后
export function projectTodos(data, code) {
  if (!data) return [];
  const rows = data.tasks.filter((t) => t.project_code === code)
    .map((t) => ({ ...t, kindName: data.kinds?.[t.kind]?.name || t.kind }));
  return [...rows.filter((t) => !t.blocked), ...rows.filter((t) => t.blocked)];
}
