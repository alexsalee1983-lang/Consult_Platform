// 六期 A122：关口预测时间线与催收分组
import { test } from "node:test";
import assert from "node:assert/strict";
import { chaseGroups, gantt, ganttTone, timeline, tone } from "./pmLine.js";

const plan = {
  start: "2027-01-04", today: "2027-01-06",
  milestones: [
    { stage: "启动", planned: "2027-01-17", predicted: "2027-01-17", slip_days: 0, status: "current" },
    { stage: "调研", planned: "2027-02-07", predicted: "2027-02-14", slip_days: 7, status: "upcoming" },
    { stage: "验收", planned: null, predicted: null, slip_days: 0, status: "upcoming" },
  ],
};

test("颜色一色一义：完成绿、落后红、顺延琥珀、按期青", () => {
  assert.equal(tone({ status: "done", slip_days: 9 }), "ok");
  assert.equal(tone({ status: "late", slip_days: 9 }), "crim");
  assert.equal(tone({ status: "upcoming", slip_days: 7 }), "amber");
  assert.equal(tone({ status: "current", slip_days: 0 }), "cyan");
});

test("时间线按日期线性铺开，未排期的里程碑不画，顺延的预测点在计划点右边", () => {
  const t = timeline(plan, 640, 20);
  assert.equal(t.points.length, 2);
  assert.equal(t.points[0].planned, t.points[0].predicted);
  assert.ok(t.points[1].predicted > t.points[1].planned);
  assert.ok(t.today >= 20 && t.today < t.points[0].planned);
  assert.equal(Math.max(...t.points.map((p) => p.predicted)), 620);
  assert.ok(t.ticks.length >= 2);
});

test("issue 1333 甘特：按周（W1 起）排开，各节点从上一节点预测结束到本节点预测结束，最少占一周", () => {
  const g = gantt({ ...plan, blackouts: [{ from: "2027-01-25", to: "2027-01-31" }] });
  assert.equal(g.weeks, 6);                                      // 01-04 → 02-14 共 6 周
  assert.deepEqual(g.rows.map((r) => [r.stage, r.from, r.span]), [["启动", 0, 2], ["调研", 2, 4]]);
  assert.deepEqual(g.blackouts.map((b) => [b.from, b.span, b.label]), [[3, 1, "01-25～01-31"]]);
  assert.equal(g.today, 0);
  assert.deepEqual(gantt({ milestones: [] }).rows, []);
});

test("issue 1333 甘特配色：完成绿、进行中青、落后红、未开始灰", () => {
  assert.deepEqual(["done", "current", "late", "upcoming"].map((s) => ganttTone({ status: s })), ["ok", "cyan", "crim", "ln2"]);
});

test("没有排期时返回空时间线", () => {
  assert.deepEqual(timeline({ milestones: [] }).points, []);
});

test("催收按资料、确认、签字分组并数逾期", () => {
  const g = chaseGroups([{ kind: "资料", overdue: true }, { kind: "资料", overdue: false }, { kind: "签字", overdue: false }]);
  assert.deepEqual(g.map((x) => [x.kind, x.items.length, x.overdue]), [["资料", 2, 1], ["确认", 0, 0], ["签字", 1, 0]]);
});
