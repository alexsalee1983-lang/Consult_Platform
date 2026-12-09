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

test("F2：驾驶舱本项目待办与我的任务?project= 同一口径，逾期另数", async () => {
  const { byProject, projectTally } = await import("./view.js");
  const xs = [
    { kind: "confirmation", ref_id: 1, project_code: "BANK-A", overdue: true },
    { kind: "selfeval", ref_id: 2, project_code: "BANK-A", overdue: false },
    { kind: "confirmation", ref_id: 3, project_code: "GRID-B", overdue: true },
    { kind: "deliverable_review", ref_id: 4, project_code: "BANK-A", blocked: "别人", overdue: true },
  ];
  assert.deepEqual(byProject(xs, "BANK-A").map((t) => t.ref_id), [1, 2]);
  assert.deepEqual(projectTally(xs, "BANK-A"), { n: 2, overdue: 1 });
  assert.equal(byProject(xs, "").length, 3);
});

test("F2：focus 定位卡，拆份卡取第一份；去处理记下卡键，办完判断是否还在", async () => {
  const { clearTaskBack, findFocus, startTask, stillOpen, taskBack, taskKey } = await import("./view.js");
  const xs = [{ kind: "kb_content", ref_id: 7, part: 1 }, { kind: "kb_content", ref_id: 7, part: 2 }, { kind: "kb_gap", ref_id: 9 }];
  assert.equal(taskKey(xs[1]), "kb_content:7#2");
  assert.equal(findFocus(xs, "kb_content:7").part, 1);
  assert.equal(findFocus(xs, "kb_gap:9").ref_id, 9);
  assert.equal(findFocus(xs, "kb_gap:8"), null);
  const m = new Map();
  const store = { setItem: (k, v) => m.set(k, v), getItem: (k) => m.get(k) ?? null, removeItem: (k) => m.delete(k) };
  startTask(xs[2], store);
  const b = taskBack(store);
  assert.equal(b.key, "kb_gap:9");
  assert.equal(stillOpen(xs, b), true);
  assert.equal(stillOpen(xs.slice(0, 2), b), false);
  clearTaskBack(store);
  assert.equal(taskBack(store), null);
});

test("C3 通知：默认只推今天必须，其余进每日汇总；可改为全推、可关汇总", () => {
  const ts = [{ layer: "today" }, { layer: "today", blocked: "等上游" }, { layer: "week" }, { layer: "wait" }];
  assert.deepEqual(notifySplit(ts, null), { push: 1, digest: 2 });
  assert.deepEqual(notifySplit(ts, { notify_mode: "urgent", notify_digest: true }), { push: 1, digest: 2 });
  assert.deepEqual(notifySplit(ts, { notify_mode: "all", notify_digest: true }), { push: 3, digest: 0 });
  assert.deepEqual(notifySplit(ts, { notify_mode: "urgent", notify_digest: false }), { push: 1, digest: 0 });
});
