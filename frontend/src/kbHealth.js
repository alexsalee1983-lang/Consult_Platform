// 六期 A64（含 A98）健康总览的口径换算：知识健康只有一个口径 B70 对账（docs/知识健康口径v3.3.md）。
// 接口：GET /api/kb/health/overview、/api/kb/health/cell（docs/知识中心开发计划v3.3.md 第四节）。
// 页面只做显示换算，不再自己算分；本文件的示意数据只给演示模式（地址带 ?demo=1）用，页面标“演示数据”。

// short 是格内小字（A137 三态：可写 / 勉强 / 不能写），label 给抽屉与读屏
export const CELL_STATES = {
  writable: { label: "可写", cls: "hc-g", short: "可写" },
  weak: { label: "勉强能写", cls: "hc-o", short: "勉强" },
  blocked: { label: "不能写", cls: "hc-r hc-x", short: "不能写" },
  undefined: { label: "需求未定义", cls: "hc-n", short: "" },
};

// A137（X18）：格内大字 = 可写章节 / 影响章节（本格涉及的已定义章节），不打 0～100 分
export function cellFraction(counts) {
  const c = counts || {};
  const ok = c.writable || 0;
  return { ok, all: ok + (c.weak || 0) + (c.blocked || 0) };
}

// 角标 = 原因，四种（54-v4 图例；X22 找不到 = 库里有但槽位检索词前 5 条命中不到）；取计数最多的一种，并列按 没有 > 过时 > 不可信 > 找不到
export const CELL_REASONS = { missing: "没有", stale: "过时", untrusted: "不可信", unfound: "找不到" };
export function cellReason(counts) {
  const r = counts?.reasons || {};
  const keys = Object.keys(CELL_REASONS).filter((k) => r[k] > 0);
  const top = keys.reduce((a, k) => (a && r[a] >= r[k] ? a : k), "");
  return top ? CELL_REASONS[top] : "";
}

// 格子颜色 = 格内章节最差一档：有不能写 → 不能写；否则有勉强 → 勉强；有可写 → 可写；全灰 → 需求未定义
export function cellState(counts) {
  const c = counts || {};
  if (c.blocked > 0) return "blocked";
  if (c.weak > 0) return "weak";
  if (c.writable > 0) return "writable";
  return "undefined";
}

export function cellTitle(product, domain, counts) {
  const c = counts || {};
  return `${product} × ${domain}：可写 ${c.writable || 0} 章 · 勉强 ${c.weak || 0} 章 · 不能写 ${c.blocked || 0} 章 · 未定义 ${c.undefined || 0} 章`;
}

// 原因只有三种（没有 / 过时 / 不可信），“即将生效”算勉强、单列
export const REASONS = { missing: "没有", stale: "过时", untrusted: "不可信", unfound: "找不到", upcoming: "即将生效" };

export function reasonText(reasons) {
  const r = reasons || {};
  const parts = Object.keys(REASONS).filter((k) => r[k] > 0).map((k) => `${REASONS[k]} ${r[k]} 处`);
  return parts.join("、");
}

export const SLOT_STATES = { ok: ["可用", "var(--ok)"], weak: ["勉强", "var(--amber)"], missing: ["缺", "var(--crim)"] };
export const LAYERS = { basis: "依据", method: "方法", practice: "实践" };

export function rateTone(rate) {
  if (rate === null || rate === undefined) return "";
  return rate >= 80 ? "ok" : rate >= 50 ? "amber" : "crim";
}

const DAY = 86400000;
const toTime = (d) => new Date(`${d}T00:00:00Z`).getTime();

// 趋势一句话：数据不足 4 周只写“趋势向好 / 放缓”；够了才给预计达标日区间（不给假精确的单日）
export function trendText(trend) {
  const pts = trend?.points || [];
  if (pts.length < 2) return "数据还少，暂不看趋势";
  const first = pts[0], last = pts[pts.length - 1];
  const delta = last.rate - first.rate;
  const dir = delta > 0 ? "趋势向好" : delta < 0 ? "趋势下滑" : "趋势持平";
  const days = Math.round((toTime(last.date) - toTime(first.date)) / DAY);
  const head = `${days} 天 ${delta > 0 ? "↑" : delta < 0 ? "↓" : "→"} ${Math.abs(delta)}`;
  if (days < 28 || !trend.eta) return `${head} · ${trend.slowing && delta > 0 ? "趋势放缓" : dir}`;
  return `${head} · ${dir}，预计 ${trend.eta}到 ${trend.target}%`;
}

// 口径变更标记：相邻两点规则版本或本体版本（B76，前一点有记录才算）不同，在后一点打标记，不与真实进步混淆
export function versionMarks(points) {
  const out = [];
  (points || []).forEach((p, i) => {
    const prev = points[i - 1];
    if (!prev) return;
    const rc = prev.rules_version !== p.rules_version;
    const oc = !!(prev.ontology_version && p.ontology_version && prev.ontology_version !== p.ontology_version);
    if (!rc && !oc) return;
    const lab = (x) => [rc && x.rules_version, oc && `本体 ${x.ontology_version}`].filter(Boolean).join(" ");
    out.push({ date: p.date, from: lab(prev), to: lab(p), at: points.length > 1 ? i / (points.length - 1) : 0, note: p.note || "" });
  });
  return out;
}

export const cellKey = (product, domain) => `${product}:${domain}`;
export function parseCellKey(v) {
  const m = /^([^:]+):([^:]+)$/.exec(v || "");
  return m ? [m[1], m[2]] : null;
}

// 去补入口：依据走采集，方法走投料箱，实践找专家（任务卡在我的任务）
export const FILL_LINKS = {
  collect: { label: "采集", to: "/kb/sources" },
  intake: { label: "投料箱", to: "/kb/intake" },
  expert: { label: "找专家", to: "/my-tasks" },
};

// 红线横幅的去处理入口（B70 只给 kind 与 text）：依据层缺口走采集，编造条款号进我的任务（规则校准卡）
// 54-v4 F08：知识管理员、咨询业务负责人、知识专家点格跳“缺口与补齐”并只显示该格（带当前筛选与 cell）
export const GAP_PATH = "/kb/gaps";
export function gapCellPath(params, key) {
  const q = new URLSearchParams(params);
  q.set("cell", key);
  return `${GAP_PATH}?${q}`;
}

export const BANNER_LINKS = { basis_rate: "/kb/sources", fabricated: "/my-tasks" };

// ---- 示意数据（只给演示模式 ?demo=1；产品与数字均为示意，客户只用虚拟代号） ----
const DOMAINS = [
  ["GOV", "治理与战略"], ["ORG", "人员与组织"], ["RSK", "风险与合规"], ["AST", "资产与配置"],
  ["NET", "网络与边界"], ["HST", "主机与应用"], ["IAM", "身份与访问"], ["DAT", "数据安全与个人信息"],
  ["MON", "安全监测与运营"], ["IR", "事件响应与报告"], ["BCM", "业务连续性与恢复"], ["SUP", "供应链与外包"],
].map(([key, name]) => ({ key, name }));

const G = { writable: 3 }, O = { writable: 1, weak: 2, reasons: { untrusted: 2 } };
const R = { writable: 1, weak: 1, blocked: 1, reasons: { missing: 2, stale: 1 } }, N = { undefined: 2 };
const rowRate = (row) => {
  const f = row.map(cellFraction).reduce((a, x) => ({ ok: a.ok + x.ok, all: a.all + x.all }), { ok: 0, all: 0 });
  return f.all ? Math.round((100 * f.ok) / f.all) : null;
};
const MOCK_ROWS = {
  SOC: [R, O, O, G, G, O, N, G, G, R, R, O],
  IRE: [R, O, O, N, N, N, N, O, R, G, O, O],
  DSM: [O, O, N, N, N, N, O, G, O, N, O, N],
  ISO: [G, O, G, O, O, O, O, O, G, O, O, O],
  NSG: [O, N, N, N, G, O, O, N, N, N, N, N],
};

export function mockOverview({ product = "", industry = "", region = "" } = {}) {
  const products = product ? [product] : Object.keys(MOCK_ROWS);
  return {
    mock: true,
    rules_version: "r2",
    updated_at: "每日 06:00",
    filters: {
      industries: ["银行", "电力", "通用"], regions: ["中国大陆", "香港", "东南亚", "非洲"],
      products: Object.keys(MOCK_ROWS), default: { product: "SOC", industry: "银行", region: "中国大陆" },
    },
    applied: { industry: industry || "银行", region: region || "中国大陆", product: product || "全部" },
    combo: { product: product || "SOC", industry: industry || "银行", region: region || "中国大陆",
      is_default: !product && !industry && !region },
    writable_rate: 62,
    writable_rate_all: 54,
    defined_rate: 74,
    banners: [],
    trend: {
      points: [
        { date: "2026-11-05", rate: 53, rules_version: "r1" },
        { date: "2026-11-19", rate: 56, rules_version: "r1" },
        { date: "2026-11-28", rate: 58, rules_version: "r2", note: "试算调参" },
        { date: "2026-12-05", rate: 62, rules_version: "r2" },
      ],
      eta: "1 月中下旬", target: 70,
    },
    domains: DOMAINS,
    cells: products.filter((p) => MOCK_ROWS[p]).map((p) => ({
      product: p,
      rate: rowRate(MOCK_ROWS[p]),
      domains: Object.fromEntries(DOMAINS.map((d, i) => [d.key, MOCK_ROWS[p][i]])),
    })),
  };
}

export function mockCell({ product, domain, industry = "", region = "" }) {
  const row = MOCK_ROWS[product];
  const i = DOMAINS.findIndex((d) => d.key === domain);
  const state = row && i >= 0 ? cellState(row[i]) : "undefined";
  const scope = `${industry || "银行"} · ${region || "中国大陆"}`;
  if (state === "undefined") {
    return { mock: true, product, domain, scope, state, chapters: [], reasons: {}, other_scopes: [], todo: [], platform_filling: null,
      basis: null, slots: [], fill: [], note: "这一格的需求（槽位）还没定义，由 Agent 起草、产品专家认可后才计入。" };
  }
  return {
    mock: true, product, domain, scope, state,
    chapters: ["差距分析报告 第 3 章", "目标方案 第 2 章"],
    needed_by: state === "blocked" ? "BANK-A 12-15 立项要用" : "",
    reasons: state === "writable" ? {} : state === "weak" ? { upcoming: 1 } : { missing: 2, untrusted: 1, upcoming: 1 },
    other_scopes: [{ scope: "电力 · 中国大陆", state: "weak", note: "GRID-B 业务机会" }],
    todo: state === "writable" ? [] : [
      { action: "认可", what: "“安全管理机构设置”公司做法", who: "SOC 专家", minutes: 15, fill: "expert" },
      { action: "访谈", what: "银行制度体系常见异议", who: "项目顾问", minutes: 15, fill: "expert" },
    ],
    platform_filling: state === "writable" ? null : { count: 3, eta: "12-09" },
    basis: {
      have: state === "blocked" ? 5 : 7, need: 7,
      items: [
        { clause: "示意法规甲 第十二条", state: "ok" },
        { clause: "示意标准乙 5.1.2", state: "ok" },
        { clause: "示意监管丙 第八条", state: state === "blocked" ? "missing" : "ok", reason: "missing" },
        { clause: "示意办法丁 第二十条", state: state === "blocked" ? "weak" : "ok", reason: "upcoming", effective: "2027-03-01" },
      ],
    },
    slots: [
      { layer: "method", title: "机构设置方法", state: "ok" },
      { layer: "method", title: "职责分工模板", state: "ok" },
      { layer: "method", title: "制度体系映射", state: state === "writable" ? "ok" : "weak", reason: "stale" },
      { layer: "practice", title: "公司做法：安全管理机构设置", state: state === "writable" ? "ok" : "missing", reason: "missing" },
      { layer: "practice", title: "坑点：银行制度体系常见异议", state: state === "writable" ? "ok" : "missing", reason: "untrusted" },
    ],
    fill: state === "writable" ? [] : ["collect", "intake", "expert"],
  };
}
