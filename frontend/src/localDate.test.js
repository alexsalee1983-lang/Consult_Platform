// 六期 A151：本地日期口径（ClientAck、Retention、StrictCards 共用）
import { test } from "node:test";
import assert from "node:assert/strict";
import { localDay } from "./localDate.js";

test("本地 0 点 30 分仍是当天，不按 UTC 退回昨天", () => {
  assert.equal(localDay(new Date(2026, 11, 8, 0, 30)), "2026-12-08");
  assert.equal(localDay(new Date(2026, 11, 8, 7, 59)), "2026-12-08");
  assert.equal(localDay(new Date(2026, 11, 31, 23, 59)), "2026-12-31");
  assert.equal(localDay(new Date(2027, 0, 1, 0, 0)), "2027-01-01");
});

// issue 1426（A185 BS20b/BS21）：接口时间一律按北京时间显示，与浏览器所在时区无关
import { bjDay, bjToday, bjDayAfter, fmtTime } from "./localDate.js";

test("UTC 时间戳按北京时间显示：16 点后算第二天", () => {
  assert.equal(fmtTime("2026-12-13T16:30:00+00:00"), "2026-12-14 00:30");
  assert.equal(fmtTime("2026-12-13T16:30:00Z"), "2026-12-14 00:30");
  assert.equal(bjDay("2026-12-13T16:30:00+00:00"), "2026-12-14");
  assert.equal(fmtTime("2026-12-13T10:05:09+08:00", { sec: true }), "2026-12-13 10:05:09");
});

test("不带时区的时间戳按 UTC 理解（后端存 UTC），纯日期原样", () => {
  assert.equal(fmtTime("2026-12-13T01:00:00"), "2026-12-13 09:00");
  assert.equal(fmtTime("2026-12-13T01:00:00.123456"), "2026-12-13 09:00");
  assert.equal(bjDay("2026-12-13"), "2026-12-13");
});

test("空值和坏值：空值给占位，坏值原样不白屏", () => {
  assert.equal(fmtTime(null), "");
  assert.equal(fmtTime("", { empty: "—" }), "—");
  assert.equal(bjDay(undefined), "");
  assert.equal(fmtTime("不是时间"), "不是时间");
  assert.equal(fmtTime("2026-12-13T16:30:00Z", { short: true }), "12-14 00:30");
});

test("北京“今天”与 N 天后：UTC 16 点后已是北京第二天", () => {
  const at = Date.UTC(2026, 11, 13, 17, 0);
  assert.equal(bjToday(at), "2026-12-14");
  assert.equal(bjDayAfter(7, at), "2026-12-21");
  assert.match(bjToday(), /^\d{4}-\d{2}-\d{2}$/);
});
