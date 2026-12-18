import assert from "node:assert/strict";
import { test } from "node:test";
import { sideBySide } from "./kbDiff.js";

test("差异视图：删改配对成一行“改”，多出来的单边成删或增，连续改动算一处", () => {
  const { rows, changes } = sideBySide(["--- v1", "+++ v2", "@@ -1,3 +1,3 @@", " 第一条", "-旧二", "+新二", "+新增三", " 尾", "-删掉"]);
  assert.deepEqual(rows.map((r) => r.kind), ["hunk", "same", "chg", "add", "same", "del"]);
  assert.deepEqual(rows[2], { kind: "chg", old: "旧二", new: "新二" });
  assert.equal(rows[3].old, "");
  assert.equal(rows[5].new, "");
  assert.equal(changes, 2);
});

test("差异视图：没有差异行时为空", () => {
  assert.deepEqual(sideBySide([]), { rows: [], changes: 0 });
  assert.deepEqual(sideBySide(undefined), { rows: [], changes: 0 });
});
