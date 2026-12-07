import assert from "node:assert/strict";
import test from "node:test";
import { LEGACY, locate, MANAGE, NODES, nodesOf, stepLights, stepName, worst } from "./navTree.js";

const PANO = { columns: [{ id: "s0", status: "done" }, { id: "s1", status: "cur" }, { id: "s2", status: "next" }, { id: "s3" }, { id: "s4" }] };

test("工序树：标准档 6 节点 18 子项，子项名 ≤4 字，路由段不重复；轻量 4 节点、深度多月度例会与验证", () => {
  const std = NODES.std;
  assert.deepEqual(std.map((n) => n[1]), ["立项", "启动会", "现场访谈", "中期汇报", "方案评审", "结项汇报"]);
  const kids = std.flatMap((n) => n[2]);
  assert.equal(kids.length, 18);
  assert.ok(kids.every(([, name]) => [...name].length <= 4));
  assert.equal(new Set(kids.map((k) => k[0])).size, kids.length);
  assert.deepEqual(NODES.lite.map((n) => n[0]), ["n0", "n1", "n2", "n5"]);
  assert.ok(NODES.deep.some((n) => n[1] === "月度例会"));
  assert.deepEqual(NODES.deep[2][2].map((k) => k[1]), ["准备", "现场", "验证", "回收"]);
  assert.equal(nodesOf(undefined), NODES.std);
  assert.deepEqual(MANAGE.map((m) => m[1]), ["交付件", "计划", "变更", "异常处理", "设置"]);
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
  assert.equal(stepLights({}, PANO, [{ seg: "requirements" }])["n1-meet"], "y");   // 关口已过但还有我的待办：先亮等我
});

test("节点灯取最要紧的子项；全未就绪为未就绪", () => {
  assert.equal(worst(["ok", "b", "y"]), "y");
  assert.equal(worst(["ok", "g"]), "g");   // 同示意 47：已完成 + 未就绪 = 节点还没完
  assert.equal(worst(["g", "g"]), "g");
  assert.equal(worst(["b", "r"]), "r");
});

test("定位：新路由、旧路由、交付件工作台都落到对应节点或项目管理", () => {
  assert.deepEqual(locate("/project/BANK-A/n2-run"), { seg: "n2-run", node: "n2" });
  assert.deepEqual(locate("/project/BANK-A/requirements"), { seg: "n1-meet", node: "n1" });
  assert.deepEqual(locate("/project/BANK-A/deliverables/D4"), { seg: "docs", node: "" });
  assert.deepEqual(locate("/project/BANK-A"), { seg: "", node: "" });
  assert.equal(LEGACY.pm, "plan");
});

test("页面标签：节点 › 子项、项目管理 › 页", () => {
  assert.equal(stepName("n3-facts"), "中期汇报 › 事实");
  assert.equal(stepName("plan"), "项目管理 › 计划");
  assert.equal(stepName("n1-meet", "std", " · "), "启动会 · 会议");
  assert.equal(stepName("nope"), "");
});
