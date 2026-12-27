import assert from "node:assert/strict";
import test from "node:test";
import { raci, reopenable } from "./stepHead.js";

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
  assert.equal(raci("p0-team", MS), null);   // issue 2013：立项三页并入项目全景，不再是工序页
  assert.equal(raci("p0-facts", MS).sign, "林舟 · 关口 0 放行");
  assert.equal(raci("docs", MS), null);   // 交付管理不是工序页
  assert.equal(raci("n3-report", []).sign, "项目经理（待配）签署 · 客户确认");   // 没配人也不空
});

test("重新打开只对本工序已签署的交付件", () => {
  const p = { deliverables: [{ code: "D4", status: "signed" }, { code: "D5", status: "signed" }, { code: "D6", status: "drafting" }, { code: "D7", status: "signed", dropped: true }] };
  assert.deepEqual(reopenable("n3-report", p), ["D4"]);
  assert.deepEqual(reopenable("n4-plan", p), ["D5"]);
  assert.deepEqual(reopenable("n3-meet", p), []);
});
