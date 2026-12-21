import { DELIV_STATUS } from "./api.js";
// 六期 A171 项目栏“项目管理”两页（设计基线 design/screens/54-全平台规划设计演示-v4.html）：
import { bjDay } from "./localDate.js";
// 交付管理一页四页签（页签在面包屑下）、交付设置三页签、驾驶舱 ⑧ 交付管理三页签摘要（只读，维护在两页）。纯函数，便于 node --test。
export const MANAGE_TABS = [["docs", "交付件"], ["plan", "计划"], ["change", "变更"], ["exc", "异常处理"]];
export const SETTING_TABS = [["team", "团队与转交"], ["custom", "定制"], ["fmt", "对外格式"]];
export const COCKPIT_TABS = [["plan", "计划"], ["biz", "商务与付款"], ["risk", "风险与变更"]];
// v4 界面禁用词（负责人 12-08）
export { BANNED_TERMS as BANNED } from "./v4Terms.js";

// 路径末段 → 交付管理页签；不是四页签之一时落在“交付件”
export function manageTab(pathname = "") {
  const seg = pathname.replace(/\/+$/, "").split("/").pop();
  return MANAGE_TABS.some(([k]) => k === seg) ? seg : "docs";
}
export const settingTab = (t) => (SETTING_TABS.some(([k]) => k === t) ? t : "team");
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

// 付款节点逐行（issue 1223，54-v4 PMBLK54“项 / 挂在 / 状态”）：按 · ； ; 换行拆，括号里是挂在哪个关口或日期
export function payNodes(text = "") {
  return String(text || "").split(/[·；;\n]+/).map((x) => x.trim()).filter(Boolean).map((x) => {
    const m = x.match(/^(.*?)\s*[（(](.+)[)）]\s*$/);
    return m ? { name: m[1].trim(), at: m[2].trim() } : { name: x, at: "—" };
  });
}

// 商务与付款按关口分组（issue 1503，工序 v2 5.7）：付款节点由合同映射挂到三关口（+ 可选关口），没映射上的单列
export const GATE_TONE = { passed: "ok", ready: "info", open: "muted", stale: "warn" };
export function payByGate(v) {
  if (!Array.isArray(v?.gates)) return null;
  return {
    rows: v.gates.map((g) => ({ id: g.id, name: `${g.name} · ${g.title}`, after: g.after, optional: !!g.optional,
      pays: (g.payments || []).map((x) => x.text), status: g.status, status_name: g.status_name })),
    unmapped: (v.unmapped || []).filter((x) => x.kind === "payment").map((x) => x.text),
  };
}

// 人日 KPI（issue 1223）：报价估算人日 + 已生效变更 + 待定变更 = 预测；没有估算（未选咨询档）返回 null
export function dayKpi(quote, chg) {
  const est = Number(quote?.days);
  if (!est) return null;
  const eff = Number(chg?.days_effective) || 0, pend = Number(chg?.days_pending) || 0;
  const predicted = Math.round((est + eff + pend) * 10) / 10;
  return { est, eff, pend, predicted, over: Math.round((predicted - est) * 10) / 10 };
}

// 燃尽（累计人日）线（issue 1223）：横轴按周，计划线 0→估算，预测线从今天的计划值到结束时的预测值。
// 平台还没有按人记录已确认人日（#1229 人日后端），实际线暂不画。没有起止日期返回 null。
export function burnLines(plan, kpi) {
  const end = plan?.finish?.predicted || plan?.finish?.planned;
  if (!kpi || !plan?.start || !end) return null;
  const day = (a, b) => (Date.parse(b) - Date.parse(a)) / 864e5;
  const weeks = Math.max(1, Math.ceil(day(plan.start, end) / 7));
  const today = Math.min(weeks, Math.max(0, Math.floor(day(plan.start, plan.today || plan.start) / 7)));
  const at = Math.round((kpi.est * today / weeks) * 10) / 10;
  return { weeks, today, plan: [[0, 0], [weeks, kpi.est]], forecast: [[today, at], [weeks, kpi.predicted]] };
}

// 驾驶舱“维护 →”去哪：计划去交付管理 › 计划，商务与风险都经变更登记
export const maintainSeg = (tab) => (tab === "plan" ? "plan" : "change");

// issue 1229 异常处理“本项目当前异常”（54-v4 P.exc）：自动触发三类——关口拒签、客户签字 / 确认逾期（迟签）、Agent 不可用（网关健康检查 llm 为 down）。
// 资料逾期属“在等谁”，不算异常。D4、D5 约定签回日期默认签署日 +3 天（迁移 0095），迟签按天数分三级。
export const agentDown = (health) => String(health?.checks?.llm || "").startsWith("down");
export function lateLevel(days = 0) {
  if (days >= 14) return "超 14 天：交付总监介入";
  if (days >= 7) return "超 7 天：驾驶舱亮黄灯，可升级到对接人上级";
  return "提醒客户联系人（平台出提醒文本，由你发出）";
}
export function currentExc(chase, health) {
  const sign = (chase?.items || []).filter((x) => x.overdue && (x.kind === "签字" || x.kind === "确认" || x.kind === "拒签"))
    .map((x) => x.kind === "拒签"
      ? { kind: "refused", code: x.code, title: `拒签 · ${x.what}`, detail: [x.source, x.route && `已分流：${x.route}`].filter(Boolean).join(" · ") }
      : { kind: "late", code: x.code, title: `迟签 +${x.late_days || 0} 天 · ${x.what}`, level: lateLevel(x.late_days),
        detail: [x.source, x.contact && `客户联系人 ${x.contact}`, x.due && `约定 ${x.due} 前签回`].filter(Boolean).join(" · ") });
  return agentDown(health)
    ? [...sign, { kind: "agent", title: "Agent 不可用", detail: "网关健康检查失败；工作台、确认卡、导出照常，Agent 项标“未检查”" }]
    : sign;
}

// issue 1229 计划（54-v4 P.plan）：页内三页签；人日累积图的点（周序号 → 累计人日）
// issue 1333（负责人 12-12 拍板 C）：人日页签下线——工时不统计、不展示，偏差只在甘特页“问题与风险”提醒
export const PLAN_TABS = [["gantt", "主计划与周报"], ["cust", "客户侧安排"]];
export const planTab = (t) => (PLAN_TABS.some(([k]) => k === t) ? t : "gantt");
// issue 1229 交付件总表（54-v4 P.docs）：状态四种——起草中、内部评审、客户确认中、定稿（另有“未开始”）。
// 需客户确认的交付件签署后、客户确认凭证未登记前算“客户确认中”；客户版取已登记的客户确认（份数与最近日期）。
export const DOC_TABS = [["list", "交付件总表"], ["ledger", "资料台账"]];
export const docTab = (t) => (DOC_TABS.some(([k]) => k === t) ? t : "list");
const FMT = { docx: "Word", pptx: "PPT", xlsx: "Excel", platform: "平台内" };
export const docKind = (components = []) => [...new Set(components.map((x) => FMT[x.format] || x.format).filter(Boolean))].join(" · ") || "—";
export function docRow(d, ack) {
  const need = !!ack?.applies;
  const acks = ack?.acks || [];
  const last = acks.map((x) => x.confirmed_on).sort().pop();
  const internal = d.revision ? `v${d.revision}` : "—";
  const client = !need ? "—（内部）" : last ? `已确认 · ${last}` : "未发";
  if (d.status === "signed" && need && !ack.confirmed) return { state: "客户确认中", cls: "c-a", internal, client, next: "登记客户确认凭证" };
  if (d.status === "signed" && d.stale) return { state: DELIV_STATUS.signed.label, cls: "c-g", internal, client, next: "需更新：上游变更后待签署人补签" };   // issue 1880
  if (d.status === "signed") return { state: DELIV_STATUS.signed.label, cls: "c-g", internal, client, next: "—" };
  if (d.status === "review") return { state: DELIV_STATUS.review.label, cls: "c-c", internal, client, next: "过质量门禁后签署" };
  if (d.status === "drafting") return { state: DELIV_STATUS.drafting.label, cls: "c-c", internal, client, next: "写完提交内部评审" };
  return { state: DELIV_STATUS.not_started.label, cls: "c-n", internal, client, next: "待前序交付件定稿后起草" };
}
// 对外文件（外发登记）：每类取最近一次导出的版本与日期
export function outFiles(ledger) {
  const last = {};
  for (const x of ledger?.exports || []) if (!last[x.kind] || x.at > last[x.kind].at) last[x.kind] = x;
  return (ledger?.kinds || []).map((k) => ({ kind: k.kind, name: k.name, type: FMT[k.format] || k.format,
    version: last[k.kind] ? `v${last[k.kind].version}` : "—",
    client: last[k.kind] ? `v${last[k.kind].version} · ${bjDay(last[k.kind].at)}` : "未发", exported: !!last[k.kind] }));
}
