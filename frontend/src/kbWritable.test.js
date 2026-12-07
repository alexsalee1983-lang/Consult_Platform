// 六期 A90、A91：知识可写标识的显示口径
import { test } from "node:test";
import assert from "node:assert/strict";
import { kbLineLink, kbLineRate, kbLineText, precheckPending, precheckText, sectionMark, tradeoffText } from "./kbWritable.js";

const view = { product: "SOC", sections: [
  { seq: 1, status: "blocked", slots: [{ slot: "d4-basis", layer: "依据", state: "missing", reasons: ["没有"] }], weak_refs: [] },
  { seq: 2, status: "weak", slots: [], weak_refs: [{ ref: "KB-000001", why: "即将生效（2027-01-01）" }] },
  { seq: 3, status: "writable", slots: [], weak_refs: [] },
  { seq: 4, status: "grey", slots: [], weak_refs: [] },
] };

test("章节：⛔ 与把握不大出标，可写和需求未定义不出", () => {
  assert.deepEqual(sectionMark(view, 1).chip, ["c-r", "知识⛔不能写"]);
  assert.match(sectionMark(view, 1).title, /写理由驳回：d4-basis（依据 · 没有）/);
  assert.deepEqual(sectionMark(view, 2).chip, ["c-a", "知识把握不大"]);
  assert.equal(sectionMark(view, 2).weakRefs[0].why, "即将生效（2027-01-01）");
  assert.equal(sectionMark(view, 3).chip, undefined);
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

test("A91：近期可写率按三档着色，点开带地域并定位到格子", () => {
  const line = { product: "SOC", defined: true, rate: 33, knowledge_blocked: 2, industry: "银行", region: "中国大陆", cell: "SOC:OPS" };
  assert.deepEqual(kbLineRate(line), { pct: 33, color: "var(--crim)", text: "近期可写率 33%" });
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

test("B48② 取舍卡：可写率、⛔ 章数、预计补齐日期与是否晚于需要日期", () => {
  const pre = { writable_rate: 33, need_by: "2027-02-01",
    tradeoff: { blocked: 1, expected_by: "2027-03-01", undated: 1, late: true } };
  assert.equal(tradeoffText(pre), "可写率 33% · ⛔ 1 章不能写 · 预计 2027-03-01 补齐（晚于需要日期 2027-02-01），另 1 项未排期");
  assert.equal(tradeoffText({ ...pre, tradeoff: { blocked: 2, expected_by: null, undated: 3, late: false } }),
    "可写率 33% · ⛔ 2 章不能写 · 补齐日期未排");
  assert.equal(tradeoffText({ tradeoff: null }), "");
});
