// 六期 issue 1755（总成附录 F.9）：时间、数字、空值统一显示的边界。服务端给 UTC，显示一律北京时间。
import { test } from "node:test";
import assert from "node:assert/strict";
import { dueInfo, fmtDue, fmtEmpty, fmtNum, fmtPct, fmtTime, fmtTimeTitle, mmdd } from "./fmt.js";

// 现在 = 北京 2026-12-20（周日）12:00 = UTC 04:00
const NOW = Date.UTC(2026, 11, 20, 4, 0);

test("fmtTime：1 小时内“N 分钟前”，不足 1 分钟算 1 分钟", () => {
  assert.equal(fmtTime("2026-12-20T03:55:00Z", NOW), "5 分钟前");
  assert.equal(fmtTime("2026-12-20T03:59:50Z", NOW), "1 分钟前");
  assert.equal(fmtTime("2026-12-20T03:01:00Z", NOW), "59 分钟前");
});

test("fmtTime：今天 HH:mm（不带时区的时间戳按 UTC）", () => {
  assert.equal(fmtTime("2026-12-20T01:30:00", NOW), "09:30");
  assert.equal(fmtTime("2026-12-19T16:00:00Z", NOW), "00:00");   // UTC 前一天，北京已是今天
});

test("fmtTime：跨日按北京日期算昨天", () => {
  assert.equal(fmtTime("2026-12-19T15:59:00Z", NOW), "昨天 23:59");
  assert.equal(fmtTime("2026-12-19T00:10:00Z", NOW), "昨天 08:10");
});

test("fmtTime：7 天内写星期，更早 MM-DD，跨年 YYYY-MM-DD", () => {
  assert.equal(fmtTime("2026-12-16T02:00:00Z", NOW), "周三 10:00");
  assert.equal(fmtTime("2026-12-14T02:00:00Z", NOW), "周一 10:00");
  assert.equal(fmtTime("2026-12-13T02:00:00Z", NOW), "12-13");
  assert.equal(fmtTime("2026-01-01T00:00:00Z", NOW), "01-01");
  assert.equal(fmtTime("2025-12-31T16:30:00Z", NOW), "01-01");   // UTC 去年，北京已是今年
  assert.equal(fmtTime("2025-12-31T10:00:00Z", NOW), "2025-12-31");
});

test("fmtTime：空与坏值不出现 null / undefined / NaN", () => {
  assert.equal(fmtTime(null, NOW), "—");
  assert.equal(fmtTime(undefined, NOW), "—");
  assert.equal(fmtTime("", NOW), "—");
  assert.equal(fmtTime("undefined", NOW), "—");
});

test("fmtTimeTitle：悬停写完整北京时间", () => {
  assert.equal(fmtTimeTitle("2026-12-19T16:05:00Z"), "2026-12-20 00:05 北京时间");
  assert.equal(fmtTimeTitle(null), "");
  assert.equal(fmtTimeTitle("坏值"), "");
});

test("fmtDue：还剩 N 天 / 今天到期 / 逾期 N 天，逾期标红", () => {
  assert.equal(fmtDue("2026-12-23", NOW), "12-23（还剩 3 天）");
  assert.equal(fmtDue("2026-12-20", NOW), "12-20（今天到期）");
  assert.deepEqual(dueInfo("2026-12-18", NOW), { text: "12-18（逾期 2 天）", late: true, days: -2 });
  assert.equal(dueInfo("2026-12-21", NOW).late, false);
  assert.equal(fmtDue("2027-01-05", NOW), "01-05（还剩 16 天）");
  assert.equal(fmtDue("2026-12-20T17:00:00Z", NOW), "12-21（还剩 1 天）");   // 时间戳按北京日期
  // 北京 0～8 点（UTC 还在前一天）也按北京日期算
  assert.equal(fmtDue("2026-12-20", Date.UTC(2026, 11, 19, 17, 0)), "12-20（今天到期）");
  assert.equal(fmtDue("", NOW), "—");
  assert.equal(fmtDue(null, NOW), "—");
});

test("mmdd：纯日期原样取月日，时间戳取北京日期", () => {
  assert.equal(mmdd("2026-12-05"), "12-05");
  assert.equal(mmdd("2026-12-04T16:30:00Z"), "12-05");
  assert.equal(mmdd(""), "");
  assert.equal(mmdd(null), "");
});

test("fmtNum：整数千分位，0 照样显示，坏值“—”", () => {
  assert.equal(fmtNum(1234567), "1,234,567");
  assert.equal(fmtNum(999), "999");
  assert.equal(fmtNum(0), "0");
  assert.equal(fmtNum("2048"), "2,048");
  assert.equal(fmtNum(null), "—");
  assert.equal(fmtNum(undefined), "—");
  assert.equal(fmtNum(NaN), "—");
});

test("fmtPct：取整，不足 1% 写“<1%”，0 照常显示", () => {
  assert.equal(fmtPct(42.6), "43%");
  assert.equal(fmtPct(0.4), "<1%");
  assert.equal(fmtPct(0), "0%");
  assert.equal(fmtPct(100), "100%");
  assert.equal(fmtPct(1, 3), "33%");
  assert.equal(fmtPct(1, 500), "<1%");
  assert.equal(fmtPct(0, 5), "0%");
  assert.equal(fmtPct(3, 0), "—");
  assert.equal(fmtPct(null), "—");
  assert.equal(fmtPct(NaN), "—");
});

test("fmtEmpty：未填“—”，可指定“不适用”“起草中”", () => {
  for (const v of [null, undefined, "", NaN, "null", "undefined", "NaN", "N/A"]) assert.equal(fmtEmpty(v), "—", String(v));
  assert.equal(fmtEmpty(null, "不适用"), "不适用");
  assert.equal(fmtEmpty("", "起草中"), "起草中");
  assert.equal(fmtEmpty(0), 0);
  assert.equal(fmtEmpty("BANK-A"), "BANK-A");
});
