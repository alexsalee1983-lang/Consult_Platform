import { test } from "node:test";
import assert from "node:assert/strict";
import { actionableCount, countBy, notifySplit, filterTasks, layerSections, toggleFilter } from "./view.js";

const tasks = [
  { kind: "confirmation", ref_id: 1, blocked: "", folded: false, layer: "today", group: "sign", domain: "project", minutes: 2 },
  { kind: "kb_content", ref_id: 2, blocked: "", folded: true, layer: "week", group: "approve", domain: "knowledge", minutes: 5 },
  { kind: "deid", ref_id: 3, blocked: "你是上传者，需另一位知识管理员确认", folded: false, layer: "today", group: "exception", domain: "knowledge" },
  { kind: "poison", ref_id: 4, blocked: "", folded: false, layer: "today", group: "exception", domain: "knowledge", minutes: 5 },
  { kind: "deliverable_review", ref_id: 5, blocked: "", folded: false, layer: "today", group: "sign", domain: "project", minutes: 15 },
];

test("角标只数本人能处理的", () => {
  assert.equal(actionableCount(tasks), 4);
  assert.equal(actionableCount(undefined), 0);
});

test("点选只看该项，再点取消", () => {
  assert.equal(toggleFilter("", "sign"), "sign");
  assert.equal(toggleFilter("sign", "sign"), "");
  assert.equal(toggleFilter("sign", "approve"), "approve");
});

test("A84：按项目 / 知识、事情类型筛选；别人的卡隐藏", () => {
  assert.deepEqual(filterTasks(tasks).map((t) => t.ref_id), [1, 2, 4, 5]);
  assert.deepEqual(filterTasks(tasks, "knowledge").map((t) => t.ref_id), [2, 4]);
  assert.deepEqual(filterTasks(tasks, "", "sign").map((t) => t.ref_id), [1, 5]);
  assert.deepEqual(filterTasks(tasks, "project", "exception"), []);
  assert.deepEqual(countBy(tasks, "domain"), { project: 2, knowledge: 2 });
  assert.equal(countBy(tasks, "group").exception, 1);
});

test("A84：三层固定顺序，层内按四类分组、保持后端顺序，空类型不列", () => {
  const s = layerSections(filterTasks(tasks));
  assert.deepEqual(s.map((x) => x.name), ["今天必须", "本周", "可以等"]);
  assert.deepEqual(s[0].groups.map((g) => g.name), ["签署与确认", "例外与处置"]);
  assert.deepEqual(s[0].groups[0].rows.map((t) => t.ref_id), [1, 5]);
  assert.equal(s[0].minutes, 22);
  assert.equal(s[2].count, 0);
  assert.deepEqual(s[2].groups, []);
});

test("C3 通知：默认只推今天必须，其余进每日汇总；可改为全推、可关汇总", () => {
  const ts = [{ layer: "today" }, { layer: "today", blocked: "等上游" }, { layer: "week" }, { layer: "wait" }];
  assert.deepEqual(notifySplit(ts, null), { push: 1, digest: 2 });
  assert.deepEqual(notifySplit(ts, { notify_mode: "urgent", notify_digest: true }), { push: 1, digest: 2 });
  assert.deepEqual(notifySplit(ts, { notify_mode: "all", notify_digest: true }), { push: 3, digest: 0 });
  assert.deepEqual(notifySplit(ts, { notify_mode: "urgent", notify_digest: false }), { push: 1, digest: 0 });
});
