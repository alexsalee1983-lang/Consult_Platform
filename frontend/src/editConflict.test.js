// 六期 A199（#1443）：冲突判定与合并提示
import { test } from "node:test";
import assert from "node:assert/strict";
import { conflictFields, conflictHint, isConflict } from "./editConflict.js";

test("409 conflict 才算编辑冲突", () => {
  assert.equal(isConflict({ status: 409, detail: { conflict: true, current_rev: 2 } }), true);
  assert.equal(isConflict({ status: 409, detail: "只有草稿能修改" }), false);
  assert.equal(isConflict({ status: 422, detail: { conflict: true } }), false);
});

test("列出与他人不同的字段并给合并提示", () => {
  const labels = { title: "标题", body: "正文", summary: "摘要" };
  const f = conflictFields({ title: "甲", body: "我的正文", summary: "" }, { title: "甲", body: "他的正文" }, labels);
  assert.deepEqual(f, ["正文"]);
  assert.match(conflictHint(f), /正文.*以最新稿为基础保存/);
  assert.match(conflictHint([]), /一致/);
});
