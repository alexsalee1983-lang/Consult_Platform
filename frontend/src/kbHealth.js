// 六期 A64（含 A98）健康总览的口径换算：知识健康只有一个口径 B70 对账（docs/知识健康口径v3.3.md）。
// 接口：GET /api/kb/health/overview、/api/kb/health/cell（docs/知识中心开发计划v3.3.md 第四节）。
// 页面只做显示换算，不再自己算分；A191（D-01）起不带示意数据、没有演示模式，接口报错照实显示。

// short 是格内小字（A137 三态：可写 / 勉强 / 不能写），label 给抽屉与读屏
export const CELL_STATES = {
  writable: { label: "可写", cls: "hc-g", short: "可写" },
  weak: { label: "勉强", cls: "hc-o", short: "勉强" },
  blocked: { label: "不能写", cls: "hc-r hc-x", short: "不能写" },
  undefined: { label: "未定义", cls: "hc-n", short: "" },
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
export const LAYERS = { basis: "依据", method: "方法", practice: "实践", sample: "样例", industry: "行业参考" };   // O7：后端 meta.LAYER_KEYS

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
// 54-v4 F08：知识管理员、业务负责人、知识专家点格跳“缺口与补齐”并只显示该格（带当前筛选与 cell）
export const GAP_PATH = "/kb/gaps";
export function gapCellPath(params, key) {
  const q = new URLSearchParams(params);
  q.set("cell", key);
  return `${GAP_PATH}?${q}`;
}

export const BANNER_LINKS = { basis_rate: "/kb/sources", fabricated: "/my-tasks" };

// A191 健康总览“30 天走势”：只取最近一点往前 30 天内的点（数字仍是接口给的，不另算）
export function trendWindow(points, days = 30) {
  const pts = points || [];
  if (!pts.length) return [];
  const from = toTime(pts[pts.length - 1].date) - days * DAY;
  return pts.filter((p) => toTime(p.date) >= from);
}
