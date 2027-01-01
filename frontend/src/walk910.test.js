// issue 1328（#910 交付侧走查，对照 54-v4）：走查修齐的小差异不回退。
// 结构守卫（A196 #1440 核对）：走查文案不回退（54-v4 原文措辞）；按源码文本断言是有意的，行为测试替代不了。
// 规则 4：与客户交流都在平台上完成，平台不外发——界面不说“发客户 / 发接口人 / 发送失败”，只说导出（自动登记）或登记已发。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const SRC = new URL(".", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const strip = (s) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`\\])\/\/.*$/gm, "$1");
const src = (p) => strip(readFileSync(SRC + p, "utf8"));

test("平台不外发：材料、日程、催收只说导出或登记", () => {
  assert.doesNotMatch(src("components/KickoffPack.jsx"), /导出发客户/);
  assert.match(src("components/KickoffPack.jsx"), /会上投屏讲，会后留档才导出（自动登记）/);
  assert.doesNotMatch(src("components/InterviewPlan.jsx"), /访谈日程（发客户）|"已发客户接口人确认/);
  assert.doesNotMatch(src("components/MaterialImport.jsx"), /审过，发接口人|发送失败/);
  assert.match(src("components/MaterialImport.jsx"), /审过，登记已发接口人/);
  assert.match(src("components/CollectSummary.jsx"), /催收在本页“导入回收”栏起草，审过后登记已发/);
});

test("启动会材料与离线确认表文案按 54-v4", () => {
  const k = src("components/KickoffPack.jsx");
  assert.match(k, /请您确认清单/);
  assert.match(k, /<th>事项<\/th>/);   // issue 2583：列名按 v10.2（取代 54-v4 的“确认事项”）
  assert.match(src("components/OfflineConfirm.jsx"), /只含会前打标“会后确认”和会上标“待定”的项/);
});

test("收尾与变更文案按 54-v4", () => {
  assert.match(src("components/ChangeRegister.jsx"), /<th>影响（Agent 评估）<\/th>/);
  assert.match(src("components/Closeout.jsx"), /确认单、授权书、验收单等/);
  assert.doesNotMatch(src("components/Retention.jsx"), /\/output`|输出页/);
});
