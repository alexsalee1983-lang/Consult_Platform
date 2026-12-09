// 六期 A143：指标看板一屏经营盘与质量事件改版的取数规则（纯函数，node --test 覆盖）。
// 只用接口给的数字、编号与分级，不出项目内容；事件描述仍只有长度与哈希。
import { ROOT_CAUSES, STEPS } from "./qualityIncidents.js";

const MIN = 60 * 1000;

// 看板上已经画出来的指标；其余“暂无数据”的折成一行
const ON_BOARD = new Set(["qualified_deliverables", "fabricated_clauses", "eval_accuracy", "gate_first_pass",
  "advice_edit_magnitude", "draft_hours", "effective_citations", "auto_publish_rate", "human_minutes_per_100", "agent_runs"]);

export const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v * 1000) / 10}%`);

export function byKey(metrics = []) {
  return Object.fromEntries(metrics.map((m) => [m.key, m]));
}

// “剩 1 小时 20 分” / “已超时 2 小时 5 分”
export function leftText(due, now = new Date()) {
  const ms = new Date(due) - now;
  const m = Math.floor(Math.abs(ms) / MIN);
  const h = Math.floor(m / 60);
  const s = h ? `${h} 小时 ${m % 60} 分` : `${Math.max(1, m)} 分`;
  return ms < 0 ? `已超时 ${s}` : `剩 ${s}`;
}

export function northConclusion(cur, prev, days) {
  if (!cur && !prev) return `近 ${days} 天还没有合格交付件`;
  const d = cur - prev;
  if (!d) return `与上一个 ${days} 天持平`;
  return d > 0 ? `▲ 比上一个 ${days} 天多 ${d} 份` : `▼ 比上一个 ${days} 天少 ${-d} 份`;
}

const isOpen = (i) => i.status !== "closed";
const uncontained = (i) => isOpen(i) && i.contain_due && !i.contained_at;
const LEVEL_RANK = { P1: 0, P2: 1, P3: 2 };

// 最急的一条：分级高的在前，同级按遏制时限早的在前
function mostUrgent(items) {
  return [...items].sort((a, b) => (LEVEL_RANK[a.level] ?? 3) - (LEVEL_RANK[b.level] ?? 3)
    || String(a.contain_due || "~").localeCompare(String(b.contain_due || "~")))[0];
}

function containHint(i, now) {
  if (!i.level) return "待分级";
  if (i.contained_at) return "已遏制";
  if (!i.contain_due) return "不设遏制时限";
  return `遏制${leftText(i.contain_due, now)}`;
}

// 三条红线灯：tone = ok / bad / na
export function redLights(metrics, incidents = [], now = new Date()) {
  const m = byKey(metrics);
  const fab = m.fabricated_clauses || {};
  const acc = m.eval_accuracy || {};
  const leaks = incidents.filter((i) => i.category === "cross_project_leak" && isOpen(i));
  const top = leaks.length ? mostUrgent(leaks) : null;
  return [
    { key: "fab", tone: fab.status === "breach" ? "bad" : fab.status === "na" ? "na" : "ok",
      title: `编造条款号 ${fab.value ?? "—"} 次`, sub: "签署交付件 + 最近一次对比评测，红线 0" },
    { key: "acc", tone: acc.status === "breach" ? "bad" : acc.status === "ok" ? "ok" : "na",
      title: `依据查询准确率 ${pct(acc.value)}`, sub: acc.status === "na" ? acc.note || "暂无数据" : "红线 ≥ 90%，最近一次对比评测" },
    top
      ? { key: "leak", tone: "bad", title: `泄漏事件 ${leaks.length} 起未关闭`, to: `/quality-incidents?id=${top.id}`,
        sub: `${top.level || "未分级"} · ${containHint(top, now)} → 质量事件` }
      : { key: "leak", tone: "ok", title: "泄漏事件 0 起未关闭", sub: "客户信息跨项目泄露，登记即进质量事件" },
  ];
}

export function naList(metrics = []) {
  return metrics.filter((m) => m.status === "na" && !ON_BOARD.has(m.key))
    .map((m) => (m.note ? `${m.name}（${m.note}）` : m.name));
}

// 自动化“谁在做”：自动 / 人工 / 抽检，一色一义
export function autoShares(ledger) {
  if (!ledger) return [];
  const rows = [["自动", ledger.auto || 0, "var(--cyan)"], ["人工", ledger.manual || 0, "var(--amber)"],
    ["抽检", ledger.spot_checks || 0, "var(--tx2)"]];
  const total = rows.reduce((s, r) => s + r[1], 0);
  if (!total) return [];
  return rows.map(([label, value, color]) => ({ label, value, color, pct: Math.round((value * 100) / total) }));
}

// 折线点串：空值跳过；纵轴从 0（或最小负值）到最大值
export function sparkPoints(values = [], w = 300, h = 60, pad = 4) {
  const nums = values.filter((v) => v !== null && v !== undefined);
  if (!nums.length) return "";
  const lo = Math.min(0, ...nums);
  const hi = Math.max(...nums);
  const span = hi - lo || 1;
  const step = values.length > 1 ? w / (values.length - 1) : 0;
  const r = (x) => Math.round(x * 10) / 10;
  return values.map((v, i) => (v === null || v === undefined ? null
    : `${r(i * step)},${r(h - pad - ((v - lo) / span) * (h - 2 * pad))}`)).filter(Boolean).join(" ");
}

// 八步进度：d 已做，c 当前一步，late 当前一步遏制超时
export function stepProgress(inc) {
  const keys = STEPS.map((s) => s.key);
  if (inc.status === "closed") return keys.map(() => "d");
  const idx = Math.max(0, keys.indexOf(inc.status === "registered" ? "register" : inc.status));
  const late = inc.overdue && !inc.contained_at;
  return keys.map((_, i) => (i <= idx ? "d" : i === idx + 1 ? (late ? "late" : "c") : ""));
}

export function levelBoxes(items = [], now = new Date()) {
  const open = items.filter(isOpen);
  return ["P1", "P2", "P3"].map((lv) => {
    const xs = open.filter((i) => i.level === lv);
    const waiting = xs.filter(uncontained);
    const top = waiting.length ? mostUrgent(waiting) : null;
    let hint = "无";
    if (top) hint = containHint(top, now);
    else if (xs.length) hint = lv === "P3" ? "不设遏制时限" : "均已遏制";
    return { level: lv, n: xs.length, hint, hot: !!top };
  });
}

// 近 N 天登记的事件按根因分（未到根因一步的记“根因待定”）；多于 3 类的并成“其他”
export function rootCauses(items = [], now = new Date(), days = 90) {
  const since = now - days * 24 * 60 * MIN;
  const recent = items.filter((i) => new Date(i.created_at) >= since);
  const counts = {};
  let pending = 0;
  for (const i of recent) {
    if (i.root_cause) counts[i.root_cause] = (counts[i.root_cause] || 0) + 1;
    else pending += 1;
  }
  const named = Object.entries(counts).sort((a, b) => b[1] - a[1]);
  const parts = named.slice(0, 3).map(([k, v]) => ({ label: ROOT_CAUSES[k] || k, value: v }));
  const rest = named.slice(3).reduce((s, [, v]) => s + v, 0);
  if (rest) parts.push({ label: "其他", value: rest });
  if (pending) parts.push({ label: "根因待定", value: pending });
  return { total: recent.length, parts };
}
