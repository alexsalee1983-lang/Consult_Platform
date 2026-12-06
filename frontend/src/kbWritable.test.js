// 六期 A90、A91：知识可写标识的显示口径
import { test } from "node:test";
import assert from "node:assert/strict";
import { kbLineLink, kbLineText, precheckPending, precheckText, sectionMark, SLOT_MARK, slotRows, slotSummary } from "./kbWritable.js";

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

// 六期 B48①：编辑器侧栏本章槽位四态（一色一义）与“转成知识任务”
test("槽位四态：一色一义，差的在前，按钮只给可转且未转的", () => {
  const v = { status: "blocked", counts: { ok: 1, short: 1, weak: 1, blocked: 2 }, slots: [
    { slot: "a", title: "日志依据", layer: "依据", state: "blocked", label: "⛔不能写", reasons: ["没有"], can_push: true, task: "pending", note: "" },
    { slot: "b", title: "b", layer: "依据", state: "blocked", label: "⛔不能写", reasons: ["没有"], can_push: false, task: "pending", note: "依据缺映射" },
    { slot: "c", title: "c", layer: "方法", state: "weak", label: "把握不大", reasons: ["不可信"], can_push: true, task: "open", task_label: "补齐中" },
    { slot: "d", title: "d", layer: "方法", state: "short", label: "有短板", reasons: ["没有"], can_push: true, task: "closed", task_label: "已补齐" },
    { slot: "e", title: "e", layer: "方法", state: "ok", label: "够写", reasons: [], can_push: false, task: "pending" },
  ] };
  assert.deepEqual(Object.keys(SLOT_MARK), ["ok", "short", "weak", "blocked"]);
  assert.ok(Object.values(SLOT_MARK).every((m) => m.bg.startsWith("var(--")));        // 只用令牌
  assert.equal(new Set(Object.values(SLOT_MARK).map((m) => m.bg)).size, 4);           // 一色一义
  const rows = slotRows(v);
  assert.deepEqual(rows.map((r) => r.slot), ["a", "b", "c", "d"]);                    // 够写不列
  assert.deepEqual(rows.map((r) => r.action), ["push", "note", "open", "closed"]);
  assert.equal(rows[0].why, "依据 · 没有");
  assert.equal(slotSummary(v), "够写 1 · 有短板 1 · 把握不大 1 · ⛔不能写 2");
  assert.equal(slotSummary({ status: "grey", counts: {}, slots: [] }), "本章需求未定义");
  assert.deepEqual(slotRows(null), []);
});
