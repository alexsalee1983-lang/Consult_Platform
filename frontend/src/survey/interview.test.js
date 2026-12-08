import { test } from "node:test";
import assert from "node:assert/strict";
import { byDay, moveTo, patchAt, same, scheduleBody, sorted } from "./interview.js";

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
