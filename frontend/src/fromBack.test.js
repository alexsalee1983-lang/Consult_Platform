// 六期 A186（issue 1428）：来源回跳与顶部全局图标条的纯逻辑
import { test } from "node:test";
import assert from "node:assert/strict";
import { fromLabel, fromOf, fromState, readFrom, stripFrom, topGroups, withFrom } from "./fromBack.js";

const u = (...roles) => ({ username: "u1", roles });

test("withFrom：站内跨页链接带上来源（去掉来源自己的 from），保留查询与锚点", () => {
  assert.equal(withFrom("/kb/gaps", "/my-tasks"), "/kb/gaps?from=%2Fmy-tasks");
  assert.equal(withFrom("/project/BANK-A/n4-plan?d=D5#c2", "/project/BANK-A?tab=a&from=%2Fmy-tasks"),
    "/project/BANK-A/n4-plan?d=D5&from=%2Fproject%2FBANK-A%3Ftab%3Da#c2");
});

test("withFrom：已带 from、同一页换参数、站外地址、没有来源时不改", () => {
  assert.equal(withFrom("/project/BANK-A/deliverables/D4?from=tasks", "/projects"), "/project/BANK-A/deliverables/D4?from=tasks");
  assert.equal(withFrom("/my-tasks?project=BANK-A", "/my-tasks"), "/my-tasks?project=BANK-A");
  assert.equal(withFrom("https://example.invalid/x", "/my-tasks"), "https://example.invalid/x");
  assert.equal(withFrom("//evil.invalid/x", "/my-tasks"), "//evil.invalid/x");
  assert.equal(withFrom("/kb/gaps", ""), "/kb/gaps");
});

test("readFrom：只认站内地址；from=tasks 等同我的任务", () => {
  assert.equal(readFrom("?from=tasks"), "/my-tasks");
  assert.equal(readFrom("?d=D5&from=%2Fproject%2FBANK-A"), "/project/BANK-A");
  assert.equal(readFrom("?from=%2F%2Fevil.invalid"), null);
  assert.equal(readFrom("?from=https%3A%2F%2Fevil.invalid"), null);
  assert.equal(readFrom("?from=%2F%5Cevil.invalid"), null);
  assert.equal(readFrom(""), null);
});

test("stripFrom：去掉 from，其余原样", () => {
  assert.equal(stripFrom("/kb/gaps?from=%2Fmy-tasks&q=1#x"), "/kb/gaps?q=1#x");
  assert.equal(stripFrom("/my-tasks"), "/my-tasks");
});

test("fromLabel：项目里按面包屑，项目外按入口名，认不出写上一页", () => {
  assert.equal(fromLabel("/my-tasks?done=1"), "我的任务");
  assert.equal(fromLabel("/project/BANK-A"), "BANK-A › 驾驶舱");
  assert.equal(fromLabel("/kb/health"), "健康总览");
  assert.equal(fromLabel("/audit/deletions"), "资料删除（只读）");
  assert.equal(fromLabel("/kb/card/version?version=3"), "知识审核");
  assert.equal(fromLabel("/nowhere"), "上一页");
});

// 54-v4 自检 P08：“pm 顶部图标条”≥2 组且无系统；“ld 顶部图标条含系统菜单”
test("54-v4 P08 顶部图标条按角色：项目经理（顾问）≥2 组无系统；业务负责人含系统菜单", () => {
  const pm = topGroups({ ...u("consultant"), managesProjects: true });
  assert.ok(pm.length >= 2);
  assert.deepEqual(pm.map((g) => g.short), ["任务", "项目", "知识"]);
  const ld = topGroups(u("project_lead"));
  const sys = ld.find((g) => g.short === "系统");
  assert.ok(sys && sys.items.length > 0);
  assert.deepEqual(topGroups(u("security_auditor")).map((g) => g.short), ["系统"]);
});

test("fromOf / fromState：地址上的 from 优先，其次路由 state；state 里的站外地址不认", () => {
  assert.equal(fromOf({ search: "?from=tasks", state: { from: "/kb/gaps" } }), "/my-tasks");
  assert.equal(fromOf({ search: "", state: { from: "/project/BANK-A" } }), "/project/BANK-A");
  assert.equal(fromOf({ search: "", state: { from: "//evil.invalid" } }), null);
  assert.equal(fromOf({ search: "", state: null }), null);
  assert.deepEqual(fromState("/kb/gaps", "/project/BANK-A?from=%2Fmy-tasks"), { from: "/project/BANK-A" });
  assert.equal(fromState("/my-tasks?project=BANK-A", "/my-tasks"), undefined);
  assert.equal(fromState("https://example.invalid/x", "/my-tasks"), undefined);
});
