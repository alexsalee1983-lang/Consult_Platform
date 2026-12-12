import assert from "node:assert/strict";
import test from "node:test";
import { raci, reopenable, stepState, waitFor } from "./stepHead.js";

const MS = [{ username: "lz", display_name: "林舟", project_role: "manager" }, { username: "xq", display_name: "许晴", project_role: "member" },
  { username: "zn", display_name: "周宁", project_role: "member" }];

test("页头三格从团队表取值：成员起草、项目经理复核与签署；会议页写会上记录；评审链页加写签分离", () => {
  const r = raci("n3-report", MS);
  assert.equal(r.input, "许晴、周宁（顾问起草）");
  assert.equal(r.review, "林舟复核 → 知识专家审阅");
  assert.equal(r.sign, "林舟签署 · 客户确认");
  assert.ok(r.split);
  assert.equal(r.note, "前置完成后自动进 许晴 的“我的任务”");
  assert.equal(raci("n3-meet", MS).input, "许晴、周宁（会上记录）");
  assert.equal(raci("n1-meet", MS).sign, "客户 · 授权书与确认单签回（关口①）");
  assert.equal(raci("p0-team", MS).review, "—（团队表本身）");
  assert.equal(raci("p0-kb", MS).input, "自动预检");
  assert.equal(raci("docs", MS), null);   // 交付管理不是工序页
  assert.equal(raci("n3-report", []).sign, "项目经理（待配）签署 · 客户确认");   // 没配人也不空
});

test("三态由工序树的灯推：完成 → 已完成，未就绪 → 未就绪，其余作业中；取不到为空", () => {
  assert.equal(stepState("ok"), "done");
  assert.equal(stepState("g"), "todo");
  for (const l of ["b", "y", "r"]) assert.equal(stepState(l), "work");
  assert.equal(stepState("x"), "skip");
  assert.equal(stepState(undefined), "");
});

test("未就绪等上一节点；重新打开只对本工序已签署的交付件", () => {
  assert.equal(waitFor("n3-report"), "现场访谈完成");
  assert.equal(waitFor("p0-team"), "立项完成");
  const p = { deliverables: [{ code: "D4", status: "signed" }, { code: "D5", status: "signed" }, { code: "D6", status: "drafting" }, { code: "D7", status: "signed", dropped: true }] };
  assert.deepEqual(reopenable("n3-report", p), ["D4"]);
  assert.deepEqual(reopenable("n4-plan", p), ["D5"]);
  assert.deepEqual(reopenable("n3-meet", p), []);
});
