// 六期 C26（#1434）：缺口来源说明、分类标签与投毒处置 5 步文案
import { test } from "node:test";
import assert from "node:assert/strict";
import { GAP_INTRO, GAP_ORIGINS, GAP_REASONS, GAP_KIND_TEXT, POISON_STEPS, poisonStep } from "./kbGapCopy.js";
import { REASONS } from "./kbHealth.js";
import { FORBIDDEN_WORDS } from "./kbPanorama.js";

const all = () => [
  ...GAP_INTRO.flatMap((x) => [x.label, x.text]),
  ...GAP_ORIGINS.flatMap((x) => [x.label, x.text]),
  ...GAP_REASONS.flatMap((x) => [x.label, x.text]),
  ...Object.values(GAP_KIND_TEXT),
  ...POISON_STEPS.flatMap((x) => [x.label, x.text]),
];

test("原因标签与健康总览角标同一套词，每种都有一句话说明", () => {
  assert.deepEqual(GAP_REASONS.map((r) => r.label), Object.values(REASONS));
  for (const r of GAP_REASONS) assert.ok(r.text && r.text.endsWith("。"), r.id);
});

test("类别说明覆盖缺口页全部筛选（默认、待挂载池、本体变更、知识审批、归档候选）", () => {
  assert.deepEqual(Object.keys(GAP_KIND_TEXT).sort(), ["", "archive", "onto", "pool", "rev"].sort());
});

test("缺口说明三句、来源五种，标签不重复且每条一句话", () => {
  assert.equal(GAP_INTRO.length, 3);
  assert.deepEqual(GAP_ORIGINS.map((o) => o.label), ["每日对账", "依据换版", "顾问反馈", "到期复核", "检索零命中"]);
  for (const x of [...GAP_INTRO, ...GAP_ORIGINS]) assert.ok(x.text.length <= 60 && x.text.endsWith("。"), x.label);
});

test("投毒处置 5 步：发现 → 冻结 → 核实处置 → 审批 → 记入质量事件", () => {
  assert.deepEqual(POISON_STEPS.map((s) => s.label), ["发现", "冻结", "核实处置", "审批", "记入质量事件"]);
  assert.match(POISON_STEPS[3].text, /不能自己批/);
});

test("后端状态映射到当前步", () => {
  assert.equal(poisonStep("notice"), 0);
  assert.equal(poisonStep("frozen"), 2);
  assert.equal(poisonStep("proposed"), 3);
  assert.equal(poisonStep("closed"), 5);
  assert.equal(poisonStep("unknown"), 0);
});

test("不出现资质结论用语和旧用词（档、隔离、审核人批）", () => {
  for (const s of all()) {
    for (const w of FORBIDDEN_WORDS) assert.ok(!s.includes(w), `${w}: ${s}`);
    assert.doesNotMatch(s, /(?<!归)档|隔离|投毒/, s);
  }
});
