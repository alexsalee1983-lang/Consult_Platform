// 六期 A130：驻场日报场次累计线、离线确认表默认选择与应用校验
import { test } from "node:test";
import assert from "node:assert/strict";
import { cumLines, initialDecisions, toApply } from "./onsiteDaily.js";

test("场次累计线两条线共用纵轴，空数据返回 null", () => {
  assert.equal(cumLines([]), null);
  const r = cumLines([{ planned: 2, done: 1 }, { planned: 4, done: 4 }], 100, 50, 0);
  assert.equal(r.max, 4);
  assert.equal(r.planned, "0.0,25.0 100.0,0.0");
  assert.equal(r.done, "0.0,37.5 100.0,0.0");
  assert.equal(cumLines([{ planned: 0, done: 0 }], 100, 50, 0).planned, "50.0,50.0");
});

test("导入后默认取建议，按回填带客户备注；按回填不写内容不能应用", () => {
  const d = initialDecisions([{ item_id: 3, proposal: "follow", note: "15 人" }, { item_id: 4, proposal: "confirm", note: "" }]);
  assert.deepEqual(d, { 3: { choice: "follow", value: "15 人" }, 4: { choice: "confirm", value: "" } });
  assert.deepEqual(toApply(d), [[{ item_id: 3, choice: "follow", value: "15 人" }, { item_id: 4, choice: "confirm", value: "" }], ""]);
  assert.match(toApply({ 5: { choice: "follow", value: " " } })[1], /改后内容/);
});
