// 六期 A171 项目栏“项目管理”两页（设计基线 design/screens/54-全平台规划设计演示-v4.html）：
// 交付管理一页四页签（页签在面包屑下）、交付设置三页签、驾驶舱 ⑧ 交付管理三页签摘要（只读，维护在两页）。纯函数，便于 node --test。
export const MANAGE_TABS = [["docs", "交付件"], ["plan", "计划与人日"], ["change", "变更"], ["exc", "异常处理"]];
export const SETTING_TABS = [["team", "团队与转交"], ["custom", "定制"], ["fmt", "对外格式"]];
export const COCKPIT_TABS = [["plan", "计划与人日"], ["biz", "商务与付款"], ["risk", "风险与变更"]];
// v4 界面禁用词（负责人 12-08）
export { BANNED_TERMS as BANNED } from "./v4Terms.js";

// 路径末段 → 交付管理页签；不是四页签之一时落在“交付件”
export function manageTab(pathname = "") {
  const seg = pathname.replace(/\/+$/, "").split("/").pop();
  return MANAGE_TABS.some(([k]) => k === seg) ? seg : "docs";
}
export const settingTab = (t) => (SETTING_TABS.some(([k]) => k === t) ? t : "team");
export const cockpitTab = (t) => (COCKPIT_TABS.some(([k]) => k === t) ? t : "plan");
export const inManage = (pathname = "") => MANAGE_TABS.some(([k]) => pathname.replace(/\/+$/, "").endsWith(`/${k}`));

// 定制只列与产品默认不同、且仍在生效的项（被后来者覆盖的不列）；待确认的只计数，去需求页办
export function custDiff(items = []) {
  return items.filter((x) => (x.status === "active" || x.status === "used") && !x.superseded);
}
export const custPending = (items = []) => items.filter((x) => x.status === "proposed" || x.status === "pending_pm").length;

// 合同要点卡里的付款节点（立项后只读，经变更登记改）
export function payments(intake) {
  const v = intake?.card?.fields?.payments?.value;
  return typeof v === "string" ? v.trim() : "";
}

// 驾驶舱“维护 →”去哪：计划去交付管理 › 计划与人日，商务与风险都经变更登记
export const maintainSeg = (tab) => (tab === "plan" ? "plan" : "change");

// issue 1229 异常处理“本项目当前异常”（54-v4 P.exc）：自动触发两类——客户签字 / 确认逾期（迟签）、Agent 不可用（网关健康检查 llm 为 down）。
// 资料逾期属“在等谁”，不算异常；拒签待后端补关口客户确认结果后接入。
export const agentDown = (health) => String(health?.checks?.llm || "").startsWith("down");
export function currentExc(chase, health) {
  const late = (chase?.items || []).filter((x) => x.overdue && (x.kind === "签字" || x.kind === "确认"))
    .map((x) => ({ kind: "late", title: `迟签 · ${x.what}`, detail: [x.source, x.contact && `客户联系人 ${x.contact}`, x.due && `约定 ${x.due} 前签回`].filter(Boolean).join(" · ") }));
  return agentDown(health)
    ? [...late, { kind: "agent", title: "Agent 不可用", detail: "网关健康检查失败；工作台、确认卡、导出照常，Agent 项标“未检查”" }]
    : late;
}
