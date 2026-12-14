import assert from "node:assert/strict";
import test from "node:test";
import { currentNode, daysTo, delivParts, findingParts, mmdd, nodeDates, railTier, TIER_SCOPE, topFindings } from "./home.js";

const PLAN = {
  start: "2026-12-07",
  milestones: [
    { stage: "启动", what: "D1 启动会材料、启动会", predicted: "2026-12-10" },
    { stage: "调研", what: "现场访谈 18 场", predicted: "2026-12-15" },
    { stage: "分析", what: "D4 差距分析报告", predicted: "2027-01-10" },
    { stage: "分析", what: "中期汇报", predicted: "2027-01-14" },
    { stage: "设计", what: "方案评审会", predicted: "2027-02-04" },
    { stage: "验收", what: "结项汇报", predicted: "2027-02-24" },
  ],
};

test("issue 1223 会议轴：每个节点带会议日期（会名优先，其次本阶段第一条里程碑），立项取开工日", () => {
  assert.deepEqual(nodeDates(PLAN, "standard"),
    { n0: "2026-12-07", n1: "2026-12-10", n2: "2026-12-15", n3: "2027-01-14", n4: "2027-02-04", n5: "2027-02-24" });
  assert.deepEqual(nodeDates(null, "standard"), {});
  assert.equal(mmdd("2027-01-14"), "01-14");
  assert.equal(mmdd(""), "");
});

test("issue 1223 当前节点：按项目阶段落到工序节点（轻量档已删，未知档位按标准档）", () => {
  assert.equal(currentNode({ phase: 0 }, "standard"), "n1");
  assert.equal(currentNode({ phase: 2 }, "standard"), "n3");
  assert.equal(currentNode({ phase: 2 }, "lite"), "n3");
  assert.equal(currentNode({ phase: 5 }, "deep"), "n5");
  assert.equal(currentNode(null, "standard"), "n0");
  assert.equal(daysTo("2027-01-14", "2027-01-08"), 6);
});

test("issue 1223 关键发现：判定分布按符合 / 部分符合 / 不符合，前三条差距高风险在前、不出现符合项", () => {
  const gj = {
    items: [{ conclusion: "met" }, { conclusion: "partial" }, { conclusion: "partial" }, { conclusion: "unmet" }, { conclusion: "" }],
    cards: [
      { fid: "F-2", domain: "数据共享", gap: "缺合同约束", risk_level: "中", conclusion: "partial" },
      { fid: "F-1", domain: "数据出境", gap: "出境自评估未报", risk_level: "高", conclusion: "unmet" },
      { fid: "F-3", domain: "分类分级", gap: "未覆盖非结构化", risk_level: "高", conclusion: "partial" },
      { fid: "F-4", domain: "个人信息", gap: "缺告知", risk_level: "低", conclusion: "partial" },
    ],
  };
  assert.deepEqual(findingParts(gj).map((p) => [p.label, p.value]), [["符合", 1], ["部分符合", 2], ["不符合", 1]]);
  assert.deepEqual(topFindings(gj).map((x) => x.fid), ["F-1", "F-3", "F-2"]);
  assert.deepEqual(findingParts(null), []);
});

test("issue 1223 交付件环：状态文案取 DELIV_STATUS（A194），去掉的不算", () => {
  const ds = [{ code: "D1", status: "signed" }, { code: "D2", status: "drafting" }, { code: "D3", status: "review" },
    { code: "D4", status: "not_started" }, { code: "D5", status: "drafting", dropped: true }];
  assert.deepEqual(delivParts(ds).map((p) => [p.label, p.value]), [["已签署", 1], ["起草中", 1], ["待签署", 1], ["未开始", 1]]);
});

test("issue 1223 项目栏档位行：交付深度 · 数据保护（术语表 T01/T02）", () => {
  assert.equal(railTier({ depth: "standard", tier: "standard" }), "标准 · 标准保护");
  assert.equal(railTier({ depth: "deep", tier: "strict" }), "深度 · 严格保护");
  assert.equal(railTier({ tier: "standard" }), "标准 · 标准保护");
  assert.ok(TIER_SCOPE.standard.no.includes("月度例会"));
});
