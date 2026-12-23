// 六期 v3.5 5.15（issue 1587）：现场调研三条界面的纯函数。依据：总成 v3.5 5.15.1～5.15.4、演示 v10 p59-onsite。
// 数据全部来自后端 /research/*（#1585），这里只做显示口径：标签与热键、场次分段、矩阵五态外观、访谈列折叠、筛行、覆盖率关口。

// 访谈专用 5 标签（键 1～5）；客户会仍用自己的五个标签（5.6），两套不混用
export const NOTE_TAGS = [
  { key: "fact", name: "现状事实", tone: "c-c" },
  { key: "lead", name: "证据线索", tone: "c-g" },
  { key: "gap", name: "疑似差距", tone: "c-a" },
  { key: "ask", name: "待追问·转其他部门", tone: "c-c" },
  { key: "sensitive", name: "敏感措辞", tone: "c-r" },
];
export const hotkeyTag = (k) => NOTE_TAGS[Number(k) - 1]?.key ?? null;

// 场次两段：访谈 会前 / 会上（会上末尾“收尾”）；观察、技术验证只有记录段。没有“会后”。
export function segmentsOf(kind) {
  if (kind === "interview") return [["pre", "会前"], ["in", "会上"]];
  return [["in", kind === "observe" ? "观察表" : "验证记录"]];
}

// 题卡四键（5.13.3）
export const CARD_KEYS = [["confirmed", "证实"], ["refuted", "推翻"], ["partial", "部分"], ["need_evidence", "需补证"]];

// 格子五态：一色一义 + 形状（2.5、A124）
export const CELL_LOOK = {
  none: { name: "未取证", color: "var(--ln2)", shape: "empty" },
  said: { name: "有说法", color: "var(--cyan)", shape: "ring" },
  evidenced: { name: "有证据", color: "var(--cyan)", shape: "disc" },
  verified: { name: "证实", color: "var(--ok)", shape: "check" },
  conflict: { name: "矛盾", color: "var(--crim)", shape: "cross" },
};
export const ROW_TONE = { todo: "muted", said: "info", verified: "ok", conflict: "danger" };

const RANK = { none: 0, said: 1, conflict: 1.5, evidenced: 2, verified: 3 };
export const bestState = (states) => states.reduce((a, s) => ((RANK[s] ?? 0) > (RANK[a] ?? 0) ? s : a), "none");

export const FOLD_AT = 5;   // 访谈部门超过 5 个默认折叠为一列
export function collapseInterview(columns, rows, open) {
  const iv = columns.filter((c) => c.group === "interview");
  if (open || iv.length <= FOLD_AT) return { columns, rows, folded: false };
  const keys = new Set(iv.map((c) => c.key));
  const at = columns.findIndex((c) => keys.has(c.key));
  const cols = columns.filter((c) => !keys.has(c.key));
  cols.splice(at, 0, { key: "interview", name: `访谈（${iv.length} 部门）`, group: "interview", folded: true });
  const out = rows.map((r) => {
    const ivc = r.cells.filter((c) => keys.has(c.source));
    const merged = { source: "interview", state: bestState(ivc.map((c) => c.state)), pending: ivc.some((c) => c.pending), folded: true };
    const cells = r.cells.filter((c) => !keys.has(c.source));
    cells.splice(at, 0, merged);
    return { ...r, cells };
  });
  return { columns: cols, rows: out, folded: true };
}

// 筛行：某个格子态（点计数条）或 unmet（覆盖率未达：未证实且未放弃）
export function filterRows(rows, f) {
  if (!f) return rows;
  if (f === "unmet") return rows.filter((r) => r.state !== "verified" && !r.waived);
  return rows.filter((r) => r.cells.some((c) => c.state === f));
}

export const domainOf = (cp) => (cp.includes(".") ? cp.split(".")[0] : cp);

// 中期关口第六条：没有未取证行（放弃 / 转后补的除外）且已证实 ≥ 阈值
export function coverageGate(cov) {
  if (!cov) return null;
  const pct = Math.round((cov.ratio || 0) * 100), line = Math.round((cov.threshold || 0) * 100);
  return { pct, line, untouched: (cov.untouched || []).length, met: pct >= line && !(cov.untouched || []).length };
}

export const pointSessionHref = (code, sid) => `/project/${encodeURIComponent(code)}/n2-run?tab=sess&s=${sid}`;

// ---- issue 1595（A238）：现场调研页骨架与路由（总成 5.13.3、5.15；演示 v10 p59-onsite） ----
// 页签次序按演示；默认页签是场次（useTab 取 keys[0]，调用方把 sess 放第一）
// issue 2034（v10 p59-onsite）：第三页签名同 v10“回收”
export const ONSITE_TABS = [["ov", "总览"], ["sess", "场次"], ["collect", "回收"]];

// 场次类型标识（技术验证只深度交付才排得出来，后端日程决定，这里只管显示）
export const KIND_BADGE = {
  interview: { name: "访谈", tone: "c-c" },
  observe: { name: "观察", tone: "c-g" },
  tech: { name: "技术验证", tone: "c-a" },
};

// 场次列表按日期或部门分组；kind 非空时只留该类型。日期升序、未定日期最后；部门按首次出现、未定部门最后
export function groupSessions(sessions, by = "date", kind = "") {
  const list = (sessions || []).filter((s) => !kind || s.kind === kind);
  const keyOf = by === "dept" ? (s) => s.dept || "" : (s) => s.day || "";
  const map = new Map();
  for (const s of list) { const k = keyOf(s); if (!map.has(k)) map.set(k, []); map.get(k).push(s); }
  let keys = [...map.keys()].filter(Boolean);
  if (by !== "dept") keys.sort();
  if (map.has("")) keys = [...keys, ""];
  const none = by === "dept" ? "未定部门" : "未定日期";
  return keys.map((k) => ({ key: k || "-", label: k ? (by === "dept" ? k : k.slice(5)) : none, items: map.get(k) }));
}

// 旧路由映射单放 onsiteLegacy.js（App 主包只引它，守构建体积 G12）
export { LEGACY_SEGS, legacyOnsite } from "./onsiteLegacy.js";

// issue 1741：空态“看示例（BANK-A）”用的只读示例取证矩阵（附录 F.2）。纯前端静态虚拟数据，不调后端、不进任何真实计数。
const sc = (source, state) => ({ source, state, state_name: "", pending: false, manual: false });
const srow = (checkpoint, state, state_name, s) => ({ checkpoint, state, state_name, open_asks: 0, waived: false,
  cells: ["survey", "interview:信息科技部", "observe", "docs"].map((k, i) => sc(k, s[i])) });
export const SAMPLE_MATRIX = {
  columns: [{ key: "survey", name: "问卷" }, { key: "interview:信息科技部", name: "访谈 · 信息科技部", group: "interview" },
    { key: "observe", name: "观察" }, { key: "docs", name: "资料" }],
  rows: [
    srow("ORG.01", "verified", "已证实", ["said", "said", "none", "verified"]),
    srow("ORG.02", "said", "已答未证", ["said", "none", "none", "none"]),
    srow("RSK.01", "conflict", "有冲突", ["said", "conflict", "none", "none"]),
    srow("OPS.01", "todo", "未取证", ["none", "none", "none", "none"]),
  ],
  counts: { none: 10, said: 4, evidenced: 0, verified: 1, conflict: 1 },
  coverage: { total: 4, verified: 1, ratio: 0.25, threshold: 0.8, untouched: ["OPS.01"], waived: [] },
};

// issue 1867（总成附录 F.5 记录台键位、5.13.3“+ 临时加卡”）：焦点不在输入框时的记录台键 → 动作。
// Shift+1～4 标当前题卡；W / S 或 ↑ / ↓ 切卡；A 临时加卡；T 转交其他部门。1～5 由速记框、P 由陪填、Ctrl+Enter 由收尾各自处理。
const SHIFT_DIGIT = { "!": 1, "@": 2, "#": 3, "$": 4 };
const digitOf = (e) => (/^Digit[1-9]$/.test(e.code || "") ? Number(e.code.slice(5)) : SHIFT_DIGIT[e.key] ?? Number(e.key));
export function recKey(e) {
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  if (e.shiftKey) {
    const n = digitOf(e);
    if (n >= 1 && n <= 4) return { mark: CARD_KEYS[n - 1][0] };
  }
  const k = (e.key || "").toLowerCase();
  if (k === "w" || k === "arrowup") return { move: -1 };
  if (k === "s" || k === "arrowdown") return { move: 1 };
  if (k === "a") return { add: true };
  if (k === "t") return { transfer: true };
  return null;
}
// 输入框内只认 Alt 组合：Alt+1～5 改本条标签，Alt+C 改挂点
export function inputKey(e) {
  if (!e.altKey || e.ctrlKey || e.metaKey) return null;
  const n = digitOf(e);
  if (n >= 1 && n <= 5) return { tag: NOTE_TAGS[n - 1].key };
  if (e.code === "KeyC" || (e.key || "").toLowerCase() === "c") return { anchor: true };
  return null;
}
