import { test } from "node:test";
import assert from "node:assert/strict";
import { byDay, calWeeks, inBlackout, moveTo, patchAt, same, scheduleBody, sorted, weekDays, weekTitle } from "./interview.js";

const S = [
  { name: "张三", role: "SOC 主管", date: "2027-03-02", start: "09:00", end: "10:00" },
  { name: "李四", role: "值班分析员", date: "2027-03-01", start: "14:00", end: "14:45" },
];

test("按日分组、日内按开始时间排", () => {
  const g = byDay(S);
  assert.deepEqual(g.map(([d]) => d), ["2027-03-01", "2027-03-02"]);
  assert.equal(g[1][1][0].s.name, "张三");
  assert.equal(g[1][1][0].i, 0);          // 带回原下标，拖动用
});

test("拖到另一天只改日期，时段不变；同一天不动", () => {
  const m = moveTo(S, 0, "2027-03-03");
  assert.equal(m[0].date, "2027-03-03");
  assert.equal(m[0].start, "09:00");
  assert.equal(S[0].date, "2027-03-02");  // 不改原数组
  assert.equal(moveTo(S, 0, "2027-03-02"), S);
});

test("改单场时间、比对是否有改动", () => {
  const p = patchAt(S, 1, { start: "15:00", end: "15:45" });
  assert.equal(p[1].start, "15:00");
  assert.equal(same(S, sorted(S)), true);  // 顺序不同不算改动
  assert.equal(same(S, p), false);
});

test("自动排入参：取启动会回流的名单与窗口，名单或窗口缺就返回提示", () => {
  const inputs = { people: [{ name: "张三", role: "SOC 主管" }], blackout: [{ start: "2027-03-02", end: null }] };
  assert.match(scheduleBody(inputs, { start: "", end: "" }).error, /现场窗口/);
  assert.match(scheduleBody({ ...inputs, people: [] }, { start: "2027-03-01", end: "2027-03-05" }).error, /受访名单/);
  const b = scheduleBody(inputs, { start: "2027-03-01", end: "2027-03-05" });
  assert.deepEqual(b, { people: inputs.people, window: { start: "2027-03-01", end: "2027-03-05" }, blackout: inputs.blackout });
});

// issue 2422（60-v10 p59-survey-prep 日程页签“周历”）：按周分页，一周一屏，周一到周五，有周末场次才加周末
test("周历：现场窗口与场次覆盖的周（周一起），窗口跨周分两周", () => {
  assert.deepEqual(calWeeks(S, { start: "2027-03-01", end: "2027-03-05" }), ["2027-03-01"]);
  assert.deepEqual(calWeeks(S, { start: "2027-03-04", end: "2027-03-10" }), ["2027-03-01", "2027-03-08"]);
  assert.deepEqual(calWeeks([{ ...S[0], date: "2027-03-17" }], { start: "", end: "" }), ["2027-03-15"]);
  assert.deepEqual(calWeeks([], null), []);
});

test("周历：一周列周一到周五；有周末场次才加周末；标题写月日与第几周", () => {
  assert.deepEqual(weekDays("2027-03-01", S), ["2027-03-01", "2027-03-02", "2027-03-03", "2027-03-04", "2027-03-05"]);
  assert.equal(weekDays("2027-03-01", [{ ...S[0], date: "2027-03-06" }]).length, 7);
  assert.equal(weekTitle("2027-03-01", 0, 2), "周历 · 3 月 1 日 – 5 日（第 1 周 / 共 2 周）");
  assert.equal(weekTitle("2027-03-29", 1, 2), "周历 · 3 月 29 日 – 4 月 2 日（第 2 周 / 共 2 周）");
});

test("周历：客户不可用时段（启动会回流）按日判断，end 为空即单日", () => {
  const b = [{ start: "2027-03-02", end: null }, { start: "2027-03-04", end: "2027-03-05" }];
  assert.equal(inBlackout("2027-03-02", b), true);
  assert.equal(inBlackout("2027-03-03", b), false);
  assert.equal(inBlackout("2027-03-05", b), true);
  assert.equal(inBlackout("2027-03-05", undefined), false);
});
