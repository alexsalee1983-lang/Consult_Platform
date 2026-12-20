// 六期 A130：离线确认表默认选择与应用校验
import { test } from "node:test";
import assert from "node:assert/strict";
import { initialDecisions, toApply } from "./onsiteDaily.js";

test("导入后默认取建议，按回填带客户备注；按回填不写内容不能应用", () => {
  const d = initialDecisions([{ item_id: 3, proposal: "follow", note: "15 人" }, { item_id: 4, proposal: "confirm", note: "" }]);
  assert.deepEqual(d, { 3: { choice: "follow", value: "15 人" }, 4: { choice: "confirm", value: "" } });
  assert.deepEqual(toApply(d), [[{ item_id: 3, choice: "follow", value: "15 人" }, { item_id: 4, choice: "confirm", value: "" }], ""]);
  assert.match(toApply({ 5: { choice: "follow", value: " " } })[1], /改后内容/);
});
