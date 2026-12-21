// 六期 工序 v2 4.6 / 6.1（issue 1502）：关口 0 与知识准备度卡的纯函数（GateChecklist、KbReadiness 共用，便于单测）。
import { chapterName } from "./kbWritable.js";
import { DELIV_NAME } from "./delivNames.js";
import { gapStatusText } from "./kbGapCopy.js";

// 关口页：全部满足才可放行
export const gateReady = (checks) => Array.isArray(checks) && checks.length > 0 && checks.every((c) => c.met);

// 知识准备度热力格：一色一义，绿可写 / 琥珀短板 / 猩红无知识（与全景环的“已确认 / 待核 / 缺口”同一套令牌）
export const HEAT = {
  writable: ["var(--ok)", "可写"],
  weak: ["var(--amber)", "短板"],
  blocked: ["var(--crim)", "无知识"],
};

// 章节键“产品.D4.ch5”按交付件分行；行名只用中文名，不上内部编号
export function heatRows(pre) {
  if (!pre?.defined) return [];
  const rows = new Map();
  for (const c of pre.chapters || []) {
    if (!HEAT[c.status]) continue;
    const m = /^[^.]+\.(D\d)\.ch(\d+)$/.exec(c.chapter || "");
    const deliv = m ? m[1] : "other";
    if (!rows.has(deliv)) rows.set(deliv, { deliv, name: m ? DELIV_NAME[deliv] || "交付件" : "其他章节", cells: [] });
    rows.get(deliv).cells.push({ key: c.chapter, status: c.status, name: chapterName(c.chapter, pre.product), n: m ? Number(m[2]) : 0 });
  }
  return [...rows.values()].sort((a, b) => a.deliv.localeCompare(b.deliv));
}

// 只列需要顾问动手的补齐卡：补一句经验、投料箱补样例、还没推入补齐计划的；自动采集、专家认可、项目沉淀不列
const HAND = { extract: "补一句经验", solicit: "投料箱补样例" };
export function handCards(pre) {
  if (!pre?.defined) return [];
  const out = [];
  for (const c of pre.chapters || []) {
    if (c.status === "writable" || !HEAT[c.status]) continue;
    const gaps = (pre.gaps || []).filter((g) => (g.chapters || []).includes(c.chapter) && g.state !== "closed");
    const name = chapterName(c.chapter, pre.product);
    if (!gaps.length) { out.push({ key: c.chapter, name, what: "补一句经验或指定参考", by: pre.need_by || "", gapId: null }); continue; }
    const g = gaps.find((x) => !x.pushed) || gaps.find((x) => HAND[x.route]);
    if (!g) continue;
    out.push({ key: c.chapter, name, what: g.pushed ? HAND[g.route] : "生成补齐计划", by: g.need_by || pre.need_by || "", gapId: g.id ?? null, status: gapStatusText(g) });
  }
  return out.sort((a, b) => (a.by || "9").localeCompare(b.by || "9"));
}

// 总成 6.8 A1：“去补齐”按角色分流——知识专家、知识管理员去缺口与补齐那一条；项目成员去投料箱，按缺口预填挂载位置（复用“补这个”）
export function fillLink(card, user) {
  const roles = user?.roles || [];
  if (roles.includes("knowledge_expert") || roles.includes("knowledge_admin")) {
    return card.gapId ? `/kb/gaps?gap=${card.gapId}&scope=all` : "/kb/gaps";
  }
  return card.gapId ? `/kb/intake?gap=${card.gapId}` : `/kb/intake?topic=${encodeURIComponent(card.name)}`;
}

// 补齐期限时间轴：各缺口的补齐期限 + 起草日（需要日期）；按日期排序去重
export function fillTimeline(pre) {
  if (!pre?.defined) return [];
  const by = new Map();
  for (const g of pre.gaps || []) {
    if (g.need_by && g.state !== "closed") by.set(g.need_by, { day: g.need_by, kind: "fill", n: (by.get(g.need_by)?.n || 0) + 1 });
  }
  if (pre.need_by) by.set(pre.need_by, { day: pre.need_by, kind: "draft", n: by.get(pre.need_by)?.n || 0 });
  return [...by.values()].sort((a, b) => a.day.localeCompare(b.day));
}

// issue 1898（总成附录 C“各工序页 · 让 Agent 起草”前置 = 依据齐）：取后端 kb-precheck，只按交付件筛章节、不另算。
// 本交付件有“无知识”章节即依据不齐（短板能写、要核对，不拦）；业务负责人在取舍卡选了“不等，按勉强写”即放行；需求未定义或取不到不拦。
export function draftBasis(pre, dcode) {
  if (!pre?.defined || !dcode) return { ok: true, missing: [], card: null };
  if (pre.decision?.state === "decided" && pre.decision.choice === "go") return { ok: true, missing: [], card: null };
  const mine = (pre.chapters || []).filter((c) => c.status === "blocked" && (c.chapter || "").split(".")[1] === dcode);
  if (!mine.length) return { ok: true, missing: [], card: null };
  const keys = new Set(mine.map((c) => c.chapter));
  const card = handCards(pre).find((x) => keys.has(x.key)) || { key: mine[0].chapter, name: chapterName(mine[0].chapter, pre.product), gapId: null };
  return { ok: false, missing: mine.map((c) => chapterName(c.chapter, pre.product)), card };
}

export const basisTip = (b) => `依据不齐：缺 ${b.missing.slice(0, 3).join("、")}${b.missing.length > 3 ? ` 等 ${b.missing.length} 章` : ""} 的知识，补齐后再起草`;
