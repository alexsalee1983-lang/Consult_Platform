// 六期 A90、A91：知识可写标识的显示口径
import { test } from "node:test";
import assert from "node:assert/strict";
import { chapterName, kbLineLink, kbLineRate, kbLineText, mmdd, precheckCards, precheckPending, precheckRows, precheckText, sectionMark, tradeoffText, SLOT_MARK, slotRows, slotSummary, tocDot } from "./kbWritable.js";

const view = { product: "SOC", sections: [
  { seq: 1, status: "blocked", slots: [{ slot: "d4-basis", layer: "依据", state: "missing", reasons: ["没有"] }], weak_refs: [] },
  { seq: 2, status: "weak", slots: [], weak_refs: [{ ref: "KB-000001", why: "即将生效（2027-01-01）" }] },
  { seq: 3, status: "writable", slots: [], weak_refs: [], kb_updated: true },
  { seq: 4, status: "grey", slots: [], weak_refs: [] },
] };

test("章节：不能写与勉强出标，可写和需求未定义不出", () => {
  assert.deepEqual(sectionMark(view, 1).chip, ["c-r", "知识不能写"]);
  assert.match(sectionMark(view, 1).title, /写理由驳回：d4-basis（依据 · 没有）/);
  assert.deepEqual(sectionMark(view, 2).chip, ["c-a", "知识勉强"]);
  assert.equal(sectionMark(view, 2).weakRefs[0].why, "即将生效（2027-01-01）");
  assert.equal(sectionMark(view, 3).chip, undefined);
  assert.equal(sectionMark(view, 3).updated, true);      // 总成 6.8 A3：写时不能写 / 勉强，现在可写
  assert.equal(sectionMark(view, 1).updated, false);
  assert.equal(sectionMark(view, 4).chip, undefined);
  assert.equal(sectionMark(view, 9), null);
  assert.equal(sectionMark(null, 1), null);
});

test("项目页一行：知识与客户资料分开", () => {
  const line = { product: "SOC", defined: true, knowledge_blocked: 2, client_missing: 3, industry: "银行" };
  assert.equal(kbLineText(line), "知识：2 章不能写 · 客户资料：3 项未到");
  assert.equal(kbLineText({ ...line, defined: false }), "知识：需求未定义 · 客户资料：3 项未到");
  assert.equal(kbLineText(null), "");
  assert.equal(kbLineLink(line), "/kb/health?product=SOC&industry=%E9%93%B6%E8%A1%8C");
});

test("A91：知识可写率按三档着色，点开带地域并定位到格子", () => {
  const line = { product: "SOC", defined: true, rate: 33, knowledge_blocked: 2, industry: "银行", region: "中国大陆", cell: "SOC:OPS" };
  assert.deepEqual(kbLineRate(line), { pct: 33, color: "var(--crim)", text: "知识可写率 33%" });
  assert.equal(kbLineRate({ ...line, rate: 85 }).color, "var(--ok)");
  assert.equal(kbLineRate({ ...line, rate: 60 }).color, "var(--amber)");
  assert.equal(kbLineRate({ ...line, defined: false }), null);
  assert.equal(kbLineRate({ ...line, rate: null }), null);
  const q = new URLSearchParams(kbLineLink(line).split("?")[1]);
  assert.deepEqual(Object.fromEntries(q), { product: "SOC", industry: "银行", region: "中国大陆", cell: "SOC:OPS" });
});

test("A101 知识预检回显：未推入、已推入、已补齐", () => {
  const gaps = [{ key: "a", pushed: false, state: "pending" }, { key: "b", pushed: false, state: "pending" }];
  const pre = { defined: true, need_by: "2027-03-01", pushed: 0, gaps };
  assert.equal(precheckText(pre), "补齐：2 项缺口未推入 · 需在 2027-03-01 前");
  assert.equal(precheckPending(pre), true);
  const done = { ...pre, pushed: 2, gaps: [{ key: "a", pushed: true, state: "open" }, { key: "b", pushed: true, state: "closed" }] };
  assert.equal(precheckText(done), "补齐：2/2 项已推入导入计划，1 项已补齐 · 需在 2027-03-01 前");
  assert.equal(precheckPending(done), false);
  assert.equal(precheckText({ defined: false, gaps: [] }), "");
});

// issue 1362（54-v4 f-p-kb）：逐章表 交付件·章节｜状态｜缺什么｜哪天要用｜补齐方式，四卡 可写/短板/无知识/最早要用
test("知识预检逐章表与四卡（54-v4）", () => {
  assert.equal(chapterName("DSM.D4.ch05", "DSM"), "差距分析报告 · 第 5 章");
  assert.equal(chapterName("SOC.事件响应", "SOC"), "事件响应");
  const pre = { defined: true, product: "DSM", need_by: "2027-01-20", counts: { writable: 41, weak: 5, blocked: 1 },
    chapters: [{ chapter: "DSM.D2.ch3", status: "weak", label: "勉强" }, { chapter: "DSM.D4.ch5", status: "weak", label: "勉强" },
      { chapter: "DSM.D5.ch1", status: "writable", label: "可写" }, { chapter: "DSM.D6.ch2", status: "blocked", label: "不能写" }],
    gaps: [{ key: "a", layer: "依据", chapters: ["DSM.D2.ch3"], pushed: true, state: "open", state_label: "补齐中", route: "collect", need_by: "2026-12-15" },
      { key: "b", layer: "样例", chapters: ["DSM.D4.ch5"], pushed: false, state: "pending", state_label: "未推入", route: "", need_by: null }] };
  const rows = precheckRows(pre);
  assert.deepEqual(rows.map((r) => [r.name, r.label, r.missing, r.needBy, r.way]), [
    ["调研包 · 第 3 章", "短板", "依据", "2026-12-15", "已自动排补齐 · 补齐中"],
    ["差距分析报告 · 第 5 章", "短板", "样例", "2027-01-20", "待生成补齐计划"],
    ["目标方案 · 第 1 章", "可写", "—", "2027-01-20", "—"],
    ["制度包 · 第 2 章", "无知识", "—", "2027-01-20", "需你补一句经验或指定参考"],
  ]);
  assert.deepEqual(precheckCards(pre), { writable: 41, total: 47, weak: 5, blocked: 1, earliest: "2026-12-15", earliestOf: "调研包 · 第 3 章" });
  assert.equal(mmdd("2026-12-15"), "12-15");
  assert.equal(mmdd(""), "—");
  assert.deepEqual(precheckRows({ defined: false }), []);
});

// 六期 B48①：编辑器侧栏本章槽位三态 + 原因（一色一义，v4 定稿）与“缺口转知识任务”
test("槽位三态：一色一义，差的在前，按钮只给可转且未转的", () => {
  const v = { status: "blocked", counts: { ok: 1, weak: 2, blocked: 2 }, slots: [
    { slot: "a", title: "日志依据", layer: "依据", state: "blocked", label: "不能写", reasons: ["没有"], can_push: true, task: "pending", note: "" },
    { slot: "b", title: "b", layer: "依据", state: "blocked", label: "不能写", reasons: ["没有", "找不到"], can_push: false, task: "pending", note: "依据缺映射" },
    { slot: "c", title: "c", layer: "方法", state: "weak", label: "勉强", reasons: ["不可信"], can_push: true, task: "open", task_label: "补齐中" },
    { slot: "d", title: "d", layer: "方法", state: "weak", label: "勉强", reasons: ["没有"], can_push: true, task: "closed", task_label: "已补齐" },
    { slot: "e", title: "e", layer: "方法", state: "ok", label: "可写", reasons: [], can_push: false, task: "pending" },
  ] };
  assert.deepEqual(Object.keys(SLOT_MARK), ["ok", "weak", "blocked"]);
  assert.ok(Object.values(SLOT_MARK).every((m) => m.bg.startsWith("var(--")));        // 只用令牌
  assert.equal(new Set(Object.values(SLOT_MARK).map((m) => m.bg)).size, 3);           // 一色一义
  const rows = slotRows(v);
  assert.deepEqual(rows.map((r) => r.slot), ["a", "b", "c", "d"]);                    // 可写不列
  assert.deepEqual(rows.map((r) => r.action), ["push", "note", "open", "closed"]);
  assert.equal(rows[1].why, "依据 · 没有、找不到");
  assert.equal(slotSummary(v), "可写 1 · 勉强 2 · 不能写 2");
  assert.equal(slotSummary({ status: "grey", counts: {}, slots: [] }), "本章需求未定义，不计缺口");
  assert.deepEqual(slotRows(null), []);
});

test("目录每章一个小点：三态同色，灰章需求未定义不带原因", () => {
  const kbw = { sections: [
    { seq: 1, status: "blocked", slots: [{ reasons: ["没有"] }, { reasons: ["没有", "过时"] }] },
    { seq: 2, status: "weak", slots: [{ reasons: ["不可信"] }] },
    { seq: 3, status: "writable", slots: [] },
    { seq: 4, status: "grey", slots: [{ reasons: ["没有"] }] },
  ] };
  assert.deepEqual(tocDot(kbw, 1), { bg: "var(--crim)", cls: "kbm-blocked", title: "知识：不能写（没有、过时）" });
  assert.deepEqual(tocDot(kbw, 2), { bg: "var(--amber)", cls: "kbm-weak", title: "知识：勉强（不可信）" });
  assert.deepEqual(tocDot(kbw, 3), { bg: "var(--ok)", cls: "kbm-ok", title: "知识：可写" });
  assert.deepEqual(tocDot(kbw, 4), { bg: "var(--tx3)", cls: "kbm-grey", title: "知识：需求未定义" });
  assert.equal(tocDot(kbw, 9), null);
  assert.equal(tocDot(null, 1), null);
});

test("B48② 取舍卡：可写率、不能写章数、预计补齐日期与是否晚于需要日期", () => {
  const pre = { writable_rate: 33, need_by: "2027-02-01",
    tradeoff: { blocked: 1, expected_by: "2027-03-01", undated: 1, late: true } };
  assert.equal(tradeoffText(pre), "可写率 33% · 1 章不能写 · 预计 2027-03-01 补齐（晚于需要日期 2027-02-01），另 1 项未排期");
  assert.equal(tradeoffText({ ...pre, tradeoff: { blocked: 2, expected_by: null, undated: 3, late: false } }),
    "可写率 33% · 2 章不能写 · 补齐日期未排");
  assert.equal(tradeoffText({ tradeoff: null }), "");
});
