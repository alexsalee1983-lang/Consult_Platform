// 六期 A171：交付管理 / 交付设置 / 驾驶舱 ⑧ 的页签与筛选规则
import assert from "node:assert/strict";
import { test } from "node:test";
import { BANNED, burnLines, COCKPIT_TABS, custDiff, dayKpi, payNodes, custPending, inManage, MANAGE_TABS, maintainSeg, manageTab, payments, SETTING_TABS, settingTab } from "./delivery.js";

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

test("issue 1223 ⑧ 商务与付款：付款节点逐行，括号里是挂在哪", () => {
  assert.deepEqual(payNodes("启动 30%（关口① 后）· 中期 40%（关口②）；验收 30%"), [
    { name: "启动 30%", at: "关口① 后" }, { name: "中期 40%", at: "关口②" }, { name: "验收 30%", at: "—" }]);
  assert.deepEqual(payNodes(""), []);
});

test("issue 1223 ⑧ 计划与人日：估算 + 已生效 + 待定变更 = 预测，超出另列", () => {
  assert.deepEqual(dayKpi({ days: 96 }, { days_effective: 0, days_pending: 6 }), { est: 96, eff: 0, pend: 6, predicted: 102, over: 6 });
  assert.deepEqual(dayKpi({ days: 70 }, null), { est: 70, eff: 0, pend: 0, predicted: 70, over: 0 });
  assert.equal(dayKpi(null, { days_effective: 3 }), null);
});

test("issue 1223 ⑧ 燃尽：计划线 0→估算，预测线从今天到结束；没有周期不画", () => {
  const plan = { start: "2027-01-04", today: "2027-01-18", week: 3, finish: { planned: "2027-03-15", predicted: "2027-03-15" } };
  const b = burnLines(plan, { est: 96, predicted: 102 });
  assert.equal(b.weeks, 10);
  assert.equal(b.today, 2);
  assert.deepEqual(b.plan, [[0, 0], [10, 96]]);
  assert.deepEqual(b.forecast, [[2, 19.2], [10, 102]]);
  assert.equal(burnLines({ start: null, finish: {} }, { est: 96, predicted: 96 }), null);
  assert.equal(burnLines(plan, null), null);
});
