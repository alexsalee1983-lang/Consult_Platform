// #2564 v10.2 版面自动对比：比对与判定是纯函数，这里测口径；浏览器里的抽取在 e2e/v10-diff.spec.js 跑
import { test } from "node:test";
import assert from "node:assert/strict";
import { DEMO_SKIP, diffSig, judge, norm, PAGES } from "./v10Layout.js";
import { P, WALK } from "./v10Walk.js";

const sig = (o) => ({ panels: [], grids: [], charts: [], tables: [], ...o });

test("一致时差异为 0", () => {
  const s = sig({ panels: ["12 域 × 4 层", "标准映射"], grids: ["2-1"], charts: ["heat", "donut"], tables: ["条目|标题"] });
  assert.deepEqual(diffSig(s, structuredClone(s)), []);
});

test("标题归一：数字与“·”后的说明不计", () => {
  assert.equal(norm("周历 · 12 月 14 日"), "周历");
  assert.equal(norm("12 域 × 4 层"), norm("12 域 × 4 层"));
  assert.equal(norm("缺口（3 条）"), "缺口");
  assert.deepEqual(diffSig(sig({ panels: ["待确认事项 · 7"] }), sig({ panels: ["待确认事项 · 9"] })), []);
});

test("面板缺、多、顺序不同都报", () => {
  const d = diffSig(sig({ panels: ["甲", "乙", "丙"] }), sig({ panels: ["丙", "甲", "丁"] }));
  assert.ok(d.includes("面板缺少「乙」"));
  assert.ok(d.includes("面板多出「丁」"));
  assert.ok(d.some((x) => x.startsWith("面板顺序不同")));
});

test("栅格比例、图表类型、表格列逐项比", () => {
  const d = diffSig(
    sig({ grids: ["3-2"], charts: ["flow", "line"], tables: ["编号|缺口|影响"] }),
    sig({ grids: ["1-1"], charts: ["line"], tables: ["编号|缺口"] }),
  );
  assert.ok(d.includes("栅格缺少「3-2」") && d.includes("栅格多出「1-1」"));
  assert.ok(d.includes("图表缺少「flow」"));
  assert.ok(d.includes("表格缺少「编号|缺口|影响」") && d.includes("表格多出「编号|缺口」"));
});

test("悬停：演示有变化而平台同类元素无变化才报；平台没有该类元素不报", () => {
  const d = diffSig(sig({ hover: { 按钮: true, 分段: true, 列表行: true } }), sig({ hover: { 按钮: false, 分段: true } }));
  assert.deepEqual(d, ["悬停无变化：按钮"]);
});

test("手风琴：平台同级 details 可同时开多个即报（演示没有 details 也按 2.13 第 2 条）", () => {
  assert.deepEqual(diffSig(sig({}), sig({ accordion: { groups: 2, single: false } })), ["手风琴：同级 details 可同时展开多个"]);
  assert.deepEqual(diffSig(sig({}), sig({ accordion: { groups: 2, single: true } })), []);
  assert.deepEqual(diffSig(sig({}), sig({ rail: { single: false } })), ["工序栏：可同时展开多个节点"]);
  assert.deepEqual(diffSig(sig({}), sig({ rail: { single: true } })), []);
});

test("判定：未强制的页只出清单；强制的页未登记差异或登记已过期都不过", () => {
  assert.equal(judge(["面板缺少「甲」"], { enforce: false }).pass, true);
  assert.equal(judge(["面板缺少「甲」"], { enforce: true }).pass, false);
  assert.equal(judge(["面板缺少「甲」"], { enforce: true, keep: ["面板缺少「甲」"] }).pass, true);
  const r = judge([], { enforce: true, keep: ["面板缺少「甲」"] });
  assert.equal(r.pass, false);
  assert.deepEqual(r.stale, ["面板缺少「甲」"]);
});

test("页表：演示页都在 v10 落点表里，路由与落点一致；先覆盖 issue 2564 列的七页", () => {
  const ids = PAGES.map((p) => p.id);
  assert.deepEqual(ids, ["kpano", "health", "gap", "intake", "kprod", "kdom", "kopsk", "qevents", "projects", "portfolio", "deletions", "p59-kickoff-pack"]);
  for (const p of PAGES) {
    assert.ok(WALK[p.id], p.id);
    assert.equal(p.route, WALK[p.id].replace(P, "/project/BANK-A"), p.id);
    assert.ok(["gw", "pm", "ex", "km", "ld", "sa", "au"].includes(p.role));
    for (const k of p.keep) assert.equal(typeof k, "string");
  }
  assert.ok(PAGES.some((p) => p.rail));
  assert.ok(DEMO_SKIP.includes(".v102"));
});

// issue 2584：知识中心三页（知识全景、健康总览、缺口与补齐）差异已清零或逐条登记保留平台，门禁强制
test("知识中心三页版面门禁强制，保留平台条目不重复", () => {
  for (const id of ["kpano", "health", "gap"]) {
    const p = PAGES.find((x) => x.id === id);
    assert.equal(p.enforce, true, id);
    assert.equal(new Set(p.keep).size, p.keep.length, id);
  }
});

// issue 2617：健康总览、缺口与补齐、投料箱的旧块列在 absent；平台页上出现即“旧块仍在”，未强制的页也不过、不可登记保留
test("旧块仍在即失败：absent 命中进差异，强制与否都不过，登记进 keep 也不放行", () => {
  for (const id of ["health", "gap", "intake"]) assert.ok(PAGES.find((x) => x.id === id).absent.length > 0, id);
  const d = diffSig(sig({}), sig({ absent: ["[aria-label='缺口怎么来的']"] }));
  assert.deepEqual(d, ["旧块仍在：[aria-label='缺口怎么来的']"]);
  assert.equal(judge(d, { enforce: false }).pass, false);
  assert.equal(judge(d, { enforce: true, keep: d }).pass, false);
  assert.equal(judge([], { enforce: false }).pass, true);
});
