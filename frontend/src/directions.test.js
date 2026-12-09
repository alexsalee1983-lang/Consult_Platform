// 六期 A129：关键方向条的状态、简述、需更新与写理由规则；只用虚拟数据。
import assert from "node:assert/strict";
import { test } from "node:test";
import { dirBrief, dirLabel, dirLight, needReason, planTab, staleText } from "./directions.js";

const D = (o) => ({ no: 1, id: 1, title: "牵头部门", state: "pending", choice: "", option: "", custom: "",
  candidates: ["风险部统筹", "科技部统筹"], recommendation: "A", stale: [], ...o });

test("已定 / 自定义 / 待定 三态的标签与简述", () => {
  assert.equal(dirLabel(D({ state: "decided", choice: "A", option: "风险部统筹" })), "已定 A");
  assert.equal(dirBrief(D({ state: "decided", choice: "A", option: "风险部统筹" })), "风险部统筹");
  assert.equal(dirLabel(D({ state: "custom", custom: "领导小组审批" })), "自定义");
  assert.equal(dirBrief(D({ state: "custom", custom: "领导小组审批" })), "领导小组审批");
  assert.equal(dirLabel(D()), "待客户定");
  assert.equal(dirBrief(D()), "候选 风险部统筹 / 科技部统筹");
});

test("待定与改选后需更新标琥珀，已定标绿", () => {
  assert.equal(dirLight(D()), "y");
  assert.equal(dirLight(D({ state: "decided", choice: "A" })), "ok");
  const s = D({ state: "decided", choice: "B", stale: ["D5", "D7"] });
  assert.equal(dirLight(s), "y");
  assert.equal(staleText(s), "目标方案、路线图");
});

test("不选推荐须写理由；页签缺省为目标方案", () => {
  const q = { recommendation: "A" };
  assert.equal(needReason(q, "A"), false);
  assert.equal(needReason(q, "B"), true);
  assert.equal(needReason({ recommendation: "" }, "B"), false);
  assert.equal(planTab("road"), "road");
  assert.equal(planTab("x"), "plan");
});
