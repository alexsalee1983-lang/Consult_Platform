import assert from "node:assert/strict";
import test from "node:test";
import { aliasTo, CLOSE_STEPS, delivStep, delivTo, DM_TABS, locate, MANAGE, manageOf, NODES, nodesOf, stepLights, stepName, STEP_ALIAS, worst } from "./navTree.js";

const PANO = { columns: [{ id: "s0", status: "done" }, { id: "s1", status: "cur" }, { id: "s2", status: "next" }, { id: "s3" }, { id: "s4" }] };

test("工序树：标准档 6 节点 18 子项（立项含全景），子项名 ≤5 字（v4“方案与制度”），路由段不重复；轻量 4 节点、深度多月度例会与验证", () => {
  const std = NODES.standard;
  assert.deepEqual(std.map((n) => n[1]), ["立项", "启动会", "调研", "中期汇报", "方案评审", "结项汇报"]);
  const kids = std.flatMap((n) => n[2]);
  assert.equal(kids.length, 18);
  assert.deepEqual(std[0][2].map((k) => k[1]), ["全景", "合同", "团队", "预检"]);   // 工序 v2 6.1：立项 · 项目全景
  assert.ok(kids.every(([, name]) => [...name].length <= 5));
  assert.equal(kids.find(([k]) => k === "n4-plan")[1], "方案与制度");
  assert.equal(new Set(kids.map((k) => k[0])).size, kids.length);
  assert.deepEqual(Object.keys(NODES), ["standard", "deep"]);   // A193：轻量档不做（#1228 Q2），lite / std 键已删
  assert.ok(NODES.deep.some((n) => n[1] === "月度例会"));
  for (const d of ["standard", "deep"]) assert.deepEqual(nodesOf(d)[2][2], [["n2-prep", "调研准备"], ["n2-run", "现场调研"]]);   // A237（总成 5.13）：调研段只留两项，深度也不另列验证
  assert.equal(nodesOf(undefined), NODES.standard);
  assert.equal(nodesOf("lite"), NODES.standard);
  assert.deepEqual(MANAGE.map((m) => m[1]), ["交付管理", "交付设置"]);   // 示意 54 v4：项目管理只两项
  assert.deepEqual(DM_TABS.map((m) => m[1]), ["交付件", "计划", "变更", "异常处理"]);
  assert.deepEqual(CLOSE_STEPS.map((m) => m[1]), ["验收", "复盘", "归档", "处置"]);   // 收尾顺序：处置最后
});

test("灯：立项已完成；已过关口完成、当前关口进行、有待办等我、未到未就绪", () => {
  const l = stepLights({ code: "BANK-A" }, PANO, [{ seg: "input" }, { seg: "analysis" }]);
  assert.equal(l["p0-contract"], "ok");
  assert.equal(l["n1-meet"], "ok");
  assert.equal(l["n2-run"], "b");
  assert.equal(l["n2-prep"], "y");
  assert.equal(l["n3-facts"], "y");
  assert.equal(l["n3-report"], "g");
  assert.equal(stepLights(null, null, null)["p0-contract"], "g");
  assert.equal(stepLights({}, PANO, [{ seg: "requirements" }])["n1-meet"], "ok");   // 需求页已删（issue 924）：要求与变更单在 交付管理 › 变更，不再点亮会议
});

test("节点灯取最要紧的子项；全未就绪为未就绪", () => {
  assert.equal(worst(["ok", "b", "y"]), "y");
  assert.equal(worst(["ok", "g"]), "g");   // 同示意 47：已完成 + 未就绪 = 节点还没完
  assert.equal(worst(["g", "g"]), "g");
  assert.equal(worst(["b", "r"]), "r");
});

test("定位：新路由、旧路由、交付件工作台都落到对应节点或项目管理", () => {
  assert.deepEqual(locate("/project/BANK-A/n2-run"), { seg: "n2-run", node: "n2" });
  assert.deepEqual(locate("/project/BANK-A/change"), { seg: "change", node: "" });
  assert.deepEqual(locate("/project/BANK-A/deliverables/D4"), { seg: "docs", node: "" });
  assert.deepEqual(locate("/project/BANK-A"), { seg: "", node: "" });
});

test("页面标签：节点 › 子项、交付管理 › 页签、交付设置；不出现节点编号", () => {
  assert.equal(stepName("n3-facts"), "中期汇报 › 事实");
  assert.equal(stepName("plan"), "交付管理 › 计划");
  assert.equal(stepName("exc"), "交付管理 › 异常处理");
  assert.equal(stepName("settings"), "交付设置");
  for (const d of ["standard", "deep"]) for (const [, , kids] of NODES[d]) for (const [seg] of kids) assert.doesNotMatch(stepName(seg, d), /[①-⑳]|D\d|n\d/);
  assert.equal(stepName("n1-meet", "standard", " · "), "启动会 · 会议");
  assert.equal(stepName("nope"), "");
});

test("项目管理归属：交付件、计划、变更、异常都亮“交付管理”，设置亮“交付设置”", () => {
  for (const s of ["docs", "plan", "change", "exc"]) assert.equal(manageOf(s), "docs");
  assert.equal(manageOf("settings"), "settings");
  assert.equal(manageOf("n2-run"), "");
});

test("吸收 PR 929 交付件状态推导：全签完成、阻断、待签署等我、起草中进行、关口已过未签进行、产品没有为本项目不做", () => {
  const dl = (code, status) => ({ code, status });
  const p = { deliverables: [dl("D1", "signed"), dl("D2", "review"), dl("D3", "drafting"), dl("D4", "drafting"), dl("D5", "signed"), dl("D6", "signed"), dl("D7", "drafting")] };
  const pano = { columns: [{ status: "done" }, { status: "done" }, { status: "cur" }, {}, {}], nodes: [{ type: "deliverable", id: "deliv:D4", status: "blk" }] };
  const l = stepLights(p, pano, []);
  assert.equal(l["n1-mat"], "ok");      // D1 已签
  assert.equal(l["n2-prep"], "y");      // D2 待签署
  assert.equal(l["n3-facts"], "b");     // D3 起草中
  assert.equal(l["n3-report"], "r");    // D4 全景阻断
  assert.equal(l["n4-plan"], "b");      // D5/D6 签了、D7 起草中
  assert.equal(l["n5-slides"], "x");    // 产品没有 D8：本项目不做
  const passed = stepLights({ deliverables: [dl("D1", "drafting")] }, { columns: [{ status: "done" }, { status: "cur" }] }, []);
  assert.equal(passed["n1-mat"], "b");  // 关口已过但没签：进行
  assert.equal(stepLights({ deliverables: [dl("D2", "drafting")], code: "X" }, PANO, [{ seg: "input" }])["n2-prep"], "y");   // 有我的待办仍先等我
  assert.equal(worst(["x", "x"]), "x");
  assert.equal(worst(["ok", "x"]), "ok");   // 不做的子项不拖节点灯
});

test("工作项 1236：独立交付件页下线，交付件工作台在所属工序页；报告页走自带工作台页签，其余落交付管理", () => {
  assert.equal(delivStep("D1"), "n1-mat");
  assert.equal(delivStep("D6"), "n4-plan");
  assert.equal(delivStep("WEEKLY"), "docs");
  assert.equal(delivTo("BANK-A", "D2"), "/project/BANK-A/n2-prep?d=D2");
  assert.equal(delivTo("BANK-A", "D4"), "/project/BANK-A/n3-report?tab=wb");
  assert.equal(delivTo("GRID B", "X9"), "/project/GRID%20B/docs?d=X9");
});

test("A237（总成 5.13）：调研段旧地址兼容跳转一个版本——回收、验证与演示旧锚点落到 调研准备 / 现场调研 的页签", () => {
  assert.deepEqual(Object.keys(STEP_ALIAS).sort(), ["n2-back", "n2-verify", "p59-assistant", "p59-collect", "p59-schedule", "p59-tech"]);
  assert.equal(aliasTo("n2-back"), "n2-run?tab=collect");
  assert.equal(aliasTo("n2-back", "?tab=follow"), "n2-run?tab=collect&sub=follow");   // 旧回收页签改记到 sub
  assert.equal(aliasTo("n2-verify", "d=D3"), "n2-run?d=D3&tab=tech");
  assert.equal(aliasTo("p59-schedule"), "n2-prep?tab=cal");
  assert.equal(aliasTo("p59-collect"), "n2-run?tab=collect");
  assert.equal(aliasTo("p59-tech"), "n2-run?tab=tech");
  assert.equal(aliasTo("p59-assistant"), "n2-run?tab=survey");
  assert.equal(aliasTo("n2-run"), "");
  assert.deepEqual(locate("/project/BANK-A/n2-back"), { seg: "n2-run", node: "n2" });
  const all = Object.values(NODES).flatMap((ns) => ns.flatMap((n) => n[2].map((k) => k[0])));
  for (const k of Object.keys(STEP_ALIAS)) assert.ok(!all.includes(k), `${k} 不再出现在左栏`);
  assert.equal(stepName("n2-run"), "调研 › 现场调研");
});
