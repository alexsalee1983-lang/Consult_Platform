// issue 1528 第 7 条：5 个工作台页签对照 v7 演示稿 WB 数据（名称与顺序一致）
import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { BENCHES, benchTabs } from "./benches.js";

const html = readFileSync(new URL("../../../design/screens/60-全平台规划设计演示-v7.html", import.meta.url), "utf8");
const wb = html.slice(html.indexOf("var WB = {"), html.indexOf("/* ---------- 工作台渲染"));

function v7Tabs(key) {
  const start = wb.indexOf(`\n    ${key}: [`);
  const end = wb.indexOf("\n    ]", start);
  return [...wb.slice(start, end).matchAll(/\{ n: "([^"]+)"/g)].map((m) => m[1]);
}

// issue 1514：总成 v3.5 5.12.2 部门分工矩阵升级为信息源地图（附录 B #17），只改名
const RENAMED = { 部门分工矩阵: "信息源地图" };
// A242（总成 v3.5 5.13.2，v10 p59-survey-prep）：调研准备在发放前加“日程”页签（原日程页搬入）
const ADDED = { survey: [["发放", "日程"]] };
// issue 2034（v10 p59-survey-prep）：访谈提纲、观察清单合成一个页签“提纲与观察表”
const MERGED = { survey: [["访谈提纲", "观察清单", "提纲与观察表"]] };
const withMerged = (k, names) => (MERGED[k] || []).reduce((xs, [a, b, n]) => xs.flatMap((x) => (x === a ? [n] : x === b ? [] : [x])), names);
const withAdded = (k, names) => (ADDED[k] || []).reduce((xs, [before, n]) => { const i = xs.indexOf(before); return [...xs.slice(0, i), n, ...xs.slice(i)]; }, names);

test("对照 v7 五个工作台：启动、调研准备、中期、方案、结项材料，页签名称与依赖顺序一致", () => {
  assert.deepEqual(Object.keys(BENCHES), ["kick", "survey", "mid", "plan", "close"]);
  for (const k of Object.keys(BENCHES)) {
    assert.deepEqual(BENCHES[k].tabs.map((t) => t[1]), withMerged(k, withAdded(k, v7Tabs(k).map((n) => RENAMED[n] || n))), k);
  }
});

test("benchTabs：每页签带 render，extra 可覆盖", () => {
  const tabs = benchTabs("close", (k) => `R-${k}`, { qa: { toc: [] } });
  assert.equal(tabs.length, 4);
  assert.equal(tabs[0].render(), "R-ppt");
  assert.deepEqual(tabs[3].toc, []);
});
