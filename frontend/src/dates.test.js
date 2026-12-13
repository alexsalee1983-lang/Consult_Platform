import { test } from "node:test";
import assert from "node:assert/strict";
import { fmtTime } from "./dates.js";

test("A194 T19：北京时间、24 小时制、YYYY-MM-DD HH:mm，不出现上午/下午", () => {
  const at = "2026-12-13T06:05:09Z";   // 北京时间 14:05:09
  assert.equal(fmtTime(at), "2026-12-13 14:05");
  assert.equal(fmtTime(at, { short: true }), "12-13 14:05");
  assert.equal(fmtTime(at, { sec: true }), "2026-12-13 14:05:09");
  assert.equal(fmtTime("2026-12-13T16:30:00Z"), "2026-12-14 00:30");
  assert.equal(fmtTime(null), "—");
  assert.equal(fmtTime("", { empty: "从未登录" }), "从未登录");
  assert.doesNotMatch(fmtTime(at), /上午|下午/);
});
