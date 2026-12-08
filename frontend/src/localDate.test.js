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
