// 六期 A228（issue 1527）：会议页三段的纯函数；只用虚拟客户 BANK-A
import assert from "node:assert/strict";
import { test } from "node:test";
import { countDest, destOf, noticeText, phaseOf, planDate, reflowRows, revision, stagesOf } from "./meetingStages.js";

test("三段按会议时间自动切换", () => {
  const now = new Date("2026-12-16T02:00:00Z");
  assert.equal(phaseOf({ m: null, now }), "pre");
  assert.equal(phaseOf({ m: { status: "open" }, date: "2026-12-18", now }), "pre");
  assert.equal(phaseOf({ m: { status: "open" }, date: "2026-12-16", now }), "live");
  assert.equal(phaseOf({ m: { status: "open" }, now }), "live");
  assert.equal(phaseOf({ m: { status: "open" }, date: "2026-12-10", now }), "post");
  assert.equal(phaseOf({ m: { status: "confirmed" }, date: "2026-12-18", now }), "post");
  assert.equal(phaseOf({ m: { status: "open" }, date: "2026-12-16", now, light: true }), "pre");
  assert.deepEqual(stagesOf(true).map((x) => x[0]), ["pre", "post"]);
  assert.deepEqual(stagesOf(false).map((x) => x[0]), ["pre", "live", "post"]);
});

test("会议计划会名对齐会议页标题", () => {
  const plans = [{ name: "启动会", date: "2026-11-26" }, { name: "中期汇报", date: "2027-01-14" }];
  assert.equal(planDate(plans, "中期汇报会"), "2027-01-14");
  assert.equal(planDate(plans, "启动会"), "2026-11-26");
  assert.equal(planDate(plans, "结项汇报会"), null);
});

test("回流行：处置与 5 标签都给默认去向，A～G 保留", () => {
  const rows = reflowRows([
    { id: 1, category: "A", category_name: "范围", label: "组织范围", result: "confirm", suggested: "总行" },
    { id: 2, category: "B", category_name: "周期", label: "现场窗口", result: "pending" },
    { id: 3, category: "A", category_name: "范围", label: "信用卡中心", result: "pending", as_change: true },
    { id: 4, category: "C", category_name: "干系人", label: "接口人", result: "", tags: ["决定"] },
    { id: 5, category: "W", value: "客户希望路线图按季度排", tags: ["客户意见"] },
    { id: 6, category: "W", value: "我方补一页说明", tag: "行动项" },
    { id: 7, category: "W", value: "没打标签的笔记" },
    { id: 8, category: "Z", value: "更正", result: "change" },
  ]);
  assert.deepEqual(rows.map((r) => [r.id, r.dest]), [[1, "项目全景"], [2, "离线确认表"], [3, "变更登记册"],
    [4, "项目全景"], [5, "项目口径"], [6, "我的任务"]]);
  assert.equal(rows[0].category, "A");
  assert.deepEqual(rows[3].tags, ["决定"]);
  assert.deepEqual(countDest(rows), { 项目全景: 2, 离线确认表: 1, 变更登记册: 1, 项目口径: 1, 我的任务: 1 });
  assert.equal(destOf({ dest: "回收台账", disp: "确认" }), "回收台账");
});

test("二次汇报修订对照只列改过的地方", () => {
  const prev = [{ key: "k1", label: "发现一", suggested: "部分符合" }, { key: "k2", label: "发现二", suggested: "不符合" }];
  const cur = [{ key: "k1", label: "发现一", suggested: "部分符合" }, { key: "k2", label: "发现二", suggested: "不符合", value: "部分符合", result: "reword" },
    { key: "k3", label: "发现三", suggested: "符合" }];
  assert.deepEqual(revision(prev, cur), [
    { key: "k2", label: "发现二", before: "不符合", after: "部分符合" },
    { key: "k3", label: "发现三", before: "（第 1 次没有）", after: "符合" }]);
});

test("通知文本只复制，不发邮件", () => {
  const t = noticeText({ code: "BANK-A", title: "启动会", when: "11-26 09:30", agenda: ["开场", "范围"], pre: ["启动会 PPT"] });
  assert.ok(t.includes("【BANK-A · 启动会 · 会议通知】"));
  assert.ok(t.includes("议程：开场、范围"));
  assert.ok(t.includes("预读件：启动会 PPT"));
});
