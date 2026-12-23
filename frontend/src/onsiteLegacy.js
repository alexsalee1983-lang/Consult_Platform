// 旧路由并入现场调研（5.13.1：调研段左栏只剩 调研准备 / 现场调研）：返回要跳转的地址，不用跳返回 null
// A237（总成 5.13）：演示旧锚点 p59-* 同样兼容跳转一个版本；LEGACY_SEGS 进左栏路由表，否则落 404
// issue 1858（总成 F.12）：补 p59-onsite（无页签 → 总览）与场次“会后”段（seg=after）；命中记一次埋点。
// 旧锚点别名与埋点保留到下一基线后删除；表外旧地址一律落统一 404（App.jsx NotFound，带回首页）
// issue 2013（总成 9.2“立项三页 → 项目全景一页”）：合同、预检并入项目全景的视图，团队只在 交付设置 › 团队与转交 维护
const OLD = { "n2-back": "n2-run?tab=collect", "n2-verify": "n2-run?tab=sess&kind=tech", "p59-schedule": "n2-prep?tab=cal",
  "p59-collect": "n2-run?tab=collect", "p59-tech": "n2-run?tab=sess&kind=tech", "p59-assistant": "n2-run?tab=sess&view=fill",
  "p0-contract": "p0-facts?view=contract", "p0-team": "settings?tab=team", "p0-kb": "p0-facts?view=kb" };
// issue 2024（60-v10 中期材料 / 方案材料各一页）：旧子项地址跳到页内页签，原查询参数（?d=、?tab=、&card=）照带
const PACK = { "n3-facts": "n3-report?part=facts", "n3-slides": "n3-report?part=slides", "n4-slides": "n4-plan?part=slides" };
const OLD_TABS = { survey: "sess&view=fill", rec: "sess", obs: "sess", daily: "sess" };
export const LEGACY_SEGS = [...Object.keys(OLD), ...Object.keys(PACK), "p59-onsite"];
const projBase = (code) => `/project/${encodeURIComponent(code)}`;

export function legacyOnsite(code, seg, search = "") {
  const p = projBase(code), b = `${p}/n2-run`;
  if (PACK[seg]) return `${p}/${PACK[seg]}${search.replace(/^\?/, "") ? `&${search.replace(/^\?/, "")}` : ""}`;
  if (OLD[seg]) return `${p}/${OLD[seg]}${seg === "p0-contract" && new URLSearchParams(search).get("new") ? "&new=1" : ""}`;   // 新建项目第 2～4 步
  const t = new URLSearchParams(search).get("tab");
  if (OLD_TABS[t]) return `${b}?tab=${OLD_TABS[t]}`;
  if (seg === "p59-onsite") return t ? `${b}${search.startsWith("?") ? search : `?${search}`}` : `${b}?tab=ov`;
  return null;
}

// 会后段：返回旧地址里的场次编号（没带 s 时为空串），不是会后段返回 null；去处要看该场有没有待确认要点，由路由取场次后用 afterHref
export function legacyAfterSid(search = "") {
  const q = new URLSearchParams(search);
  return q.get("seg") === "after" ? q.get("s") || "" : null;
}

// 来源编号与 CollectSummary.sessionSrc 同一口径（S-两位场次序号）
export function afterHref(code, s) {
  const b = `${projBase(code)}/n2-run`;
  if (!s) return `${b}?tab=collect`;
  return s.points_pending > 0 ? `${b}?tab=sess&s=${s.id}&view=points` : `${b}?tab=collect&src=S-${String(s.seq).padStart(2, "0")}`;
}

// 埋点动作名：只含旧锚点名（不含原文、查询值），非旧地址返回 null
export function legacyAction(seg, search = "") {
  if (legacyAfterSid(search) !== null) return "legacy.seg-after";
  if (OLD[seg] || PACK[seg] || seg === "p59-onsite") return `legacy.${seg}`;
  const t = new URLSearchParams(search).get("tab");
  return OLD_TABS[t] ? `legacy.${seg}.${t}` : null;
}

// issue 2071（负责人 12-23“按建议”，60-v10 左栏三项入口）：项目总览、资料删除从 /projects 页签拆成单独一页（推翻 A139/A140 页签做法）；
// 旧书签 /projects?tab=overview|deletions 兼容跳转一个基线，命中记一次埋点（同 issue 2013）。
// 旧任务卡落点 ?focus=early:代号 / kb:代号 已迁到 我的任务›审批与认可，跳我的任务（按类型筛审批与认可）。
export function legacyProjectsTab(search = "") {
  const q = new URLSearchParams(search);
  const tab = q.get("tab");
  if (tab !== "overview" && tab !== "deletions") return null;
  q.delete("tab");
  const f = q.get("focus") || "";
  if (tab === "overview" && /^(early|kb):/.test(f)) return { to: "/my-tasks", action: `legacy.projects.${f.startsWith("kb:") ? "kb" : "early"}` };
  const rest = q.toString();
  const to = tab === "overview" ? "/portfolio" : "/deletions";
  return { to: rest ? `${to}?${rest}` : to, action: `legacy.projects.${tab}` };
}
