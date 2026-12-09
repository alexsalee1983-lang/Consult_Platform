// 六期 A171：交付管理 / 交付设置 / 驾驶舱 ⑧ 的页签与筛选规则
import assert from "node:assert/strict";
import { test } from "node:test";
import { BANNED, COCKPIT_TABS, custDiff, custPending, inManage, MANAGE_TABS, maintainSeg, manageTab, payments, SETTING_TABS, settingTab } from "./delivery.js";

test("交付管理四页签、交付设置三页签、驾驶舱三页签（v4 自检）", () => {
  assert.deepEqual(MANAGE_TABS.map((x) => x[1]), ["交付件", "计划与人日", "变更", "异常处理"]);
  assert.deepEqual(SETTING_TABS.map((x) => x[1]), ["团队与转交", "定制", "对外格式"]);
  assert.deepEqual(COCKPIT_TABS.map((x) => x[1]), ["计划与人日", "商务与付款", "风险与变更"]);
  for (const [, n] of [...MANAGE_TABS, ...SETTING_TABS, ...COCKPIT_TABS]) assert.doesNotMatch(n, BANNED);
});

test("路径定页签：末段是四页签之一用它，否则落在交付件", () => {
  assert.equal(manageTab("/project/BANK-A/plan"), "plan");
  assert.equal(manageTab("/project/BANK-A/exc/"), "exc");
  assert.equal(manageTab("/project/BANK-A/whatever"), "docs");
  assert.equal(inManage("/project/BANK-A/change"), true);
  assert.equal(inManage("/project/BANK-A/settings"), false);
  assert.equal(settingTab("fmt"), "fmt");
  assert.equal(settingTab("x"), "team");
});

test("定制只列与默认不同且在生效的项，待确认的只计数", () => {
  const items = [{ id: 1, status: "active" }, { id: 2, status: "used" }, { id: 3, status: "active", superseded: true },
    { id: 4, status: "pending_pm" }, { id: 5, status: "proposed" }, { id: 6, status: "rejected" }];
  assert.deepEqual(custDiff(items).map((x) => x.id), [1, 2]);
  assert.equal(custPending(items), 2);
  assert.deepEqual(custDiff(), []);
});

test("付款节点取自合同要点卡；维护去向：计划去计划页，其余经变更登记", () => {
  assert.equal(payments({ card: { fields: { payments: { value: " 启动 30% · 验收 70% " } } } }), "启动 30% · 验收 70%");
  assert.equal(payments(null), "");
  assert.equal(maintainSeg("plan"), "plan");
  assert.equal(maintainSeg("biz"), "change");
  assert.equal(maintainSeg("risk"), "change");
});
