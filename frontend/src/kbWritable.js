// 六期 A90、A91：交付件章节与项目页的知识可写标识（后端 app/project/kb_writable.py，B70 对账三态）。
// 章节：可写不标；勉强 = 琥珀提示；不能写 = 猩红，质量门禁要求项目经理写理由驳回；需求未定义（灰）不标。
import { DELIV_NAME } from "./delivNames.js";

export const SECTION_CHIP = { weak: ["c-a", "知识勉强"], blocked: ["c-r", "知识不能写"] };

export function sectionMark(view, seq) {
  const s = view?.sections?.find((x) => x.seq === seq);
  if (!s) return null;
  const chip = SECTION_CHIP[s.status];
  const slots = (s.slots || []).map((x) => `${x.slot}（${x.layer} · ${(x.reasons || []).join("、") || x.state}）`);
  return {
    chip,
    title: chip ? (s.status === "blocked" ? "必填或依据槽位缺，质量评审会出阻断，补齐知识或由项目经理写理由驳回" : "有槽位只达勉强，评审只提示不阻断") + (slots.length ? `：${slots.join("；")}` : "") : "",
    weakRefs: s.weak_refs || [],
    updated: Boolean(s.kb_updated),   // 总成 6.8 A3：写正文时不能写 / 勉强，现在可写 →“知识有更新 · 重写本章”
  };
}

// 项目页一行：知识与客户资料分开显示；产品还没定义新格式槽位时只说需求未定义
export function kbLineText(line) {
  if (!line) return "";
  const kb = line.defined ? `知识：${line.knowledge_blocked} 章不能写` : "知识：需求未定义";
  return `${kb} · 客户资料：${line.client_missing} 项未到`;
}

// 点开到健康总览：带本项目产品、行业、地域，cell=产品:控制域 直接打开不能写的章最多的格子状态抽屉（后端 focus_cell）
export function kbLineLink(line) {
  const q = new URLSearchParams({ product: line.product });
  if (line.industry) q.set("industry", line.industry);
  if (line.region) q.set("region", line.region);
  if (line.cell) q.set("cell", line.cell);
  return `/kb/health?${q}`;
}

// A91：本项目知识可写率（项目实际行业 × 地域，B70 对账）；需求未定义或算不出时不显示
const RATE_COLOR = { ok: "var(--ok)", amber: "var(--amber)", crim: "var(--crim)" };
export function kbLineRate(line) {
  if (!line?.defined || line.rate === null || line.rate === undefined) return null;
  const tone = line.rate >= 80 ? "ok" : line.rate >= 50 ? "amber" : "crim";   // 同 kbHealth.rateTone
  return { pct: line.rate, color: RATE_COLOR[tone], text: `知识可写率 ${line.rate}%` };
}

// 六期 A101 知识预检：缺口推入导入计划的回显（后端 app/project/kb_precheck.py）
export function precheckText(pre) {
  if (!pre || !pre.defined || !pre.gaps?.length) return "";
  const n = pre.gaps.length;
  const done = pre.gaps.filter((g) => g.state === "closed").length;
  const head = pre.pushed ? `补齐：${pre.pushed}/${n} 项已推入导入计划` : `补齐：${n} 项缺口未推入`;
  return `${head}${done ? `，${done} 项已补齐` : ""} · 需在 ${pre.need_by} 前`;
}

export const precheckPending = (pre) => !!pre?.gaps?.some((g) => !g.pushed);

// 六期 issue 1362（54-v4 f-p-kb）：知识预检页逐章表与四卡。后端只给章节三态与缺口（含补齐路线、需要日期），
// 这里按章节把缺口并进来：缺什么 = 影响该章的缺口层，哪天要用 = 缺口需要日期（无则项目级起草日），补齐方式 = 路线。
export const PRE_MARK = { writable: ["c-g", "可写"], weak: ["c-a", "短板"], blocked: ["c-r", "无知识"] };
// 补齐路线（后端 gap_plan.ROUTES）→ 演示稿的四种补齐方式
const FILL_WAY = { collect: "已自动排补齐", draft: "专家认可候选", solicit: "投料箱补样例", extract: "需你补一句经验",
  project: "等项目沉淀" };

// “产品.D4.ch5” → “差距分析报告 · 第 5 章”；其他写法去掉产品前缀
export function chapterName(key, product) {
  const m = /^[^.]+\.(D\d)\.ch(\d+)$/.exec(key || "");
  if (m && DELIV_NAME[m[1]]) return `${DELIV_NAME[m[1]]} · 第 ${Number(m[2])} 章`;
  return String(key || "").replace(`${product}.`, "");
}

export function precheckRows(pre) {
  if (!pre?.defined) return [];
  return (pre.chapters || []).map((c) => {
    const gaps = (pre.gaps || []).filter((g) => (g.chapters || []).includes(c.chapter));
    const dates = gaps.map((g) => g.need_by).filter(Boolean).sort();
    const ok = c.status === "writable";
    let way = "—";
    if (!ok) {
      const g = gaps.find((x) => x.state !== "closed") || gaps[0];
      if (!g) way = "需你补一句经验或指定参考";
      else if (!g.pushed) way = "待生成补齐计划";
      else way = `${FILL_WAY[g.route] || g.route_label || "已自动排补齐"} · ${g.state_label}`;
    }
    const [cls, label] = PRE_MARK[c.status] || ["c-n", c.label];
    return { key: c.chapter, name: chapterName(c.chapter, pre.product), status: c.status, cls, label,
      missing: ok ? "—" : gaps.map((g) => g.layer).join("、") || "—", needBy: dates[0] || pre.need_by || "", way };
  });
}

// 四卡：可写章节 x / 共 n；短板（起草前需补齐）；无知识（只能出骨架）；最早要用（未写成的章里最早的需要日期）
export function precheckCards(pre) {
  const rows = precheckRows(pre);
  const open = rows.filter((r) => r.status !== "writable" && r.needBy).sort((a, b) => a.needBy.localeCompare(b.needBy));
  const first = open[0];
  const n = (s) => pre?.counts?.[s] ?? rows.filter((r) => r.status === s).length;   // 后端计数为准（章节列表最多 200 行）
  return {
    writable: n("writable"), total: n("writable") + n("weak") + n("blocked"), weak: n("weak"), blocked: n("blocked"),
    earliest: first ? first.needBy : pre?.need_by || "", earliestOf: first ? first.name : "",
  };
}

export const mmdd = (d) => (/^\d{4}-\d{2}-\d{2}$/.test(d || "") ? d.slice(5) : d || "—");

// 六期 B48①：编辑器的本章槽位三态 + 原因（后端 app/project/kb_draft_gap.py，只读 B70 对账；v4 定稿口径）。
// 一色一义，全页同此：绿 = 可写，琥珀 = 勉强（能写，要核对），猩红 = 不能写（必填或依据缺），灰 = 需求未定义（不计缺口）。
export const SLOT_MARK = {
  ok: { bg: "var(--ok)", cls: "kbm-ok", label: "可写" },
  weak: { bg: "var(--amber)", cls: "kbm-weak", label: "勉强" },
  blocked: { bg: "var(--crim)", cls: "kbm-blocked", label: "不能写" },
};
const GREY = { bg: "var(--tx3)", cls: "kbm-grey", label: "需求未定义" };
const CH_STATE = { writable: "ok", weak: "weak", blocked: "blocked" };

// 列表只列非可写的格；action：push 可转知识任务 / note 不能转（缺映射等）/ open 补齐中 / closed 已补齐
export function slotRows(v) {
  return (v?.slots || []).filter((s) => s.state !== "ok").map((s) => ({
    ...s,
    why: `${s.layer} · ${(s.reasons || []).join("、") || s.label}`,
    action: !s.can_push ? "note" : s.task === "pending" ? "push" : s.task,
  }));
}

export function slotSummary(v) {
  if (!v || v.status === "grey" || !v.slots?.length) return "本章需求未定义，不计缺口";
  return Object.entries(SLOT_MARK).map(([k, m]) => `${m.label} ${v.counts?.[k] || 0}`).join(" · ");
}

// 工作台目录每章一个小点（读 A90 kb-writable）；没有对账结果时不画
export function tocDot(view, seq) {
  const s = view?.sections?.find((x) => x.seq === seq);
  if (!s) return null;
  const m = SLOT_MARK[CH_STATE[s.status]] || GREY;
  const why = [...new Set((s.slots || []).flatMap((x) => x.reasons || []))].join("、");
  return { bg: m.bg, cls: m.cls, title: `知识：${m.label}${why && m !== GREY ? `（${why}）` : ""}` };
}

// 六期 B48② 不能写取舍卡：有不能写的章时给负责人“是否等补齐”（不拦立项；预计日期取缺口池已排的需要日期）
export function tradeoffText(pre) {
  const t = pre?.tradeoff;
  if (!t) return "";
  const rate = pre.writable_rate == null ? "" : `可写率 ${pre.writable_rate}% · `;
  const eta = t.expected_by
    ? `预计 ${t.expected_by} 补齐${t.late ? `（晚于需要日期 ${pre.need_by}）` : ""}`
    : "补齐日期未排";
  const und = t.expected_by && t.undated ? `，另 ${t.undated} 项未排期` : "";
  return `${rate}${t.blocked} 章不能写 · ${eta}${und}`;
}
