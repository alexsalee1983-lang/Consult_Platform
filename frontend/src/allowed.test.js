// 六期 F1（issue #960）：allowed_actions 判断
import assert from "node:assert/strict";
import { test } from "node:test";
import { blockedReason, can } from "./allowed.js";

test("含动作可做，不含不可做并给原因", () => {
  const o = { allowed_actions: ["confirm"], blocked_reason: "" };
  assert.equal(can(o, "confirm"), true);
  assert.equal(can(o, "reject"), false);
  const pm = { allowed_actions: [], blocked_reason: "等项目经理处理" };
  assert.equal(can(pm, "resolve"), false);
  assert.equal(blockedReason(pm, "resolve"), "等项目经理处理");
  assert.equal(blockedReason(o, "confirm"), "");
});

test("没带 allowed_actions 的对象按可做处理（后端兜底）", () => {
  assert.equal(can({}, "confirm"), true);
  assert.equal(can(null, "confirm"), true);
});
