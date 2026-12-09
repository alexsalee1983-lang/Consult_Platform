// 六期 A64（含 A98）：健康总览显示口径（B70 对账结果的换算，docs/知识健康口径v3.3.md）
import { test } from "node:test";
import assert from "node:assert/strict";
import { cellState, cellTitle, cellFraction, cellReason, reasonText, rateTone, trendText, versionMarks, cellKey, parseCellKey, mockOverview, mockCell, gapCellPath, CELL_STATES } from "./kbHealth.js";

test("格子颜色取格内章节最差一档：不能写 > 勉强 > 可写 > 需求未定义", () => {
  assert.equal(cellState({ writable: 3, weak: 1, blocked: 1 }), "blocked");
  assert.equal(cellState({ writable: 3, weak: 1 }), "weak");
  assert.equal(cellState({ writable: 3, undefined: 2 }), "writable");
  assert.equal(cellState({ undefined: 2 }), "undefined");
  assert.equal(cellState(null), "undefined");
  assert.equal(cellTitle("SOC", "治理与战略", { writable: 1, blocked: 1 }), "SOC × 治理与战略：可写 1 章 · 勉强 0 章 · 不能写 1 章 · 未定义 0 章");
});

test("原因四种：没有 / 过时 / 不可信 / 找不到（B79），即将生效单列", () => {
  assert.equal(reasonText({ missing: 2, untrusted: 1, upcoming: 1, stale: 0 }), "没有 2 处、不可信 1 处、即将生效 1 处");
  assert.equal(reasonText({ unfound: 1, missing: 1 }), "没有 1 处、找不到 1 处");
  assert.equal(reasonText({}), "");
});

test("趋势：不足 4 周只说方向；够 4 周给预计达标区间", () => {
  const short = { points: [{ date: "2026-11-20", rate: 50, rules_version: "r1" }, { date: "2026-12-05", rate: 55, rules_version: "r1" }], eta: "1 月中下旬", target: 70 };
  assert.equal(trendText(short), "15 天 ↑ 5 · 趋势向好");
  const long = { ...short, points: [{ date: "2026-11-05", rate: 53, rules_version: "r1" }, short.points[1]] };
  assert.equal(trendText(long), "30 天 ↑ 2 · 趋势向好，预计 1 月中下旬到 70%");
  assert.equal(trendText({ points: [] }), "数据还少，暂不看趋势");
  assert.equal(trendText({ points: [{ date: "2026-11-01", rate: 60 }, { date: "2026-12-05", rate: 58 }] }), "34 天 ↓ 2 · 趋势下滑");
});

test("口径变更标记：规则版本变化处打标记", () => {
  const pts = [{ date: "2026-11-05", rules_version: "r1" }, { date: "2026-11-28", rules_version: "r2", note: "试算调参" }, { date: "2026-12-05", rules_version: "r2" }];
  assert.deepEqual(versionMarks(pts), [{ date: "2026-11-28", from: "r1", to: "r2", at: 0.5, note: "试算调参" }]);
  assert.deepEqual(versionMarks([]), []);
});

test("可写率着色与格子地址", () => {
  assert.equal(rateTone(62), "amber");
  assert.equal(rateTone(85), "ok");
  assert.equal(rateTone(null), "");
  assert.deepEqual(parseCellKey(cellKey("SOC", "GOV")), ["SOC", "GOV"]);
  assert.equal(parseCellKey("bad"), null);
});

test("示意数据：按接口约定的形状，产品筛选生效；灰格抽屉说明需求未定义", () => {
  const o = mockOverview({ product: "SOC" });
  assert.equal(o.mock, true);
  assert.equal(o.domains.length, 12);
  assert.deepEqual(o.cells.map((r) => r.product), ["SOC"]);
  assert.equal(cellState(o.cells[0].domains.GOV), "blocked");
  const c = mockCell({ product: "SOC", domain: "GOV" });
  assert.equal(c.state, "blocked");
  assert.equal(c.basis.have, 5);
  assert.equal(mockCell({ product: "SOC", domain: "IAM" }).state, "undefined");
});

test("A137 格子：大字 = 可写章节 / 影响章节，角标取最多的原因（没有 / 过时 / 不可信 / 找不到），不打分", () => {
  assert.deepEqual(cellFraction({ writable: 2, weak: 1, blocked: 1 }), { ok: 2, all: 4 });
  assert.deepEqual(cellFraction(null), { ok: 0, all: 0 });
  assert.equal(cellReason({ blocked: 1, reasons: { missing: 1, untrusted: 3 } }), "不可信");
  assert.equal(cellReason({ weak: 1, reasons: { stale: 1, untrusted: 1 } }), "过时");   // 并列按 没有 > 过时 > 不可信
  assert.equal(cellReason({ weak: 1, reasons: { unfound: 2, stale: 1 } }), "找不到");   // 54-v4 X22 第四种原因
  assert.equal(cellReason({ weak: 1, reasons: { unfound: 1, untrusted: 1 } }), "不可信"); // 并列时找不到排最后
  assert.equal(cellReason({ weak: 1, reasons: { upcoming: 2 } }), "");                  // 角标只有四种原因，即将生效不上角标
  assert.ok(Object.values(CELL_STATES).every((x) => !x.label.includes("⛔")));          // 54-v4 禁用 ⛔
  assert.equal(cellReason({ writable: 3 }), "");
  const o = mockOverview();
  assert.ok(o.cells.every((r) => r.rate === null || (r.rate >= 0 && r.rate <= 100)));
});

test("54-v4 F08：点格跳缺口与补齐，带当前筛选并只显示该格", () => {
  assert.equal(gapCellPath(new URLSearchParams("industry=银行&cell=IRE:GOV"), "SOC:GOV"), `/kb/gaps?industry=${encodeURIComponent("银行")}&cell=SOC%3AGOV`);
  assert.equal(gapCellPath(new URLSearchParams(""), "SOC:GOV"), "/kb/gaps?cell=SOC%3AGOV");
});

test("B76 口径变更标记：本体升版处也打标记，早先没记本体版本的点不算", () => {
  const pts = [{ date: "2026-12-01", rules_version: "r1", ontology_version: "" },
    { date: "2026-12-02", rules_version: "r1", ontology_version: "v1" },
    { date: "2026-12-03", rules_version: "r1", ontology_version: "v2", note: "本体升版" },
    { date: "2026-12-04", rules_version: "r2", ontology_version: "v3", note: "规则变更、本体升版" }];
  assert.deepEqual(versionMarks(pts), [
    { date: "2026-12-03", from: "本体 v1", to: "本体 v2", at: 2 / 3, note: "本体升版" },
    { date: "2026-12-04", from: "r1 本体 v2", to: "r2 本体 v3", at: 1, note: "规则变更、本体升版" }]);
});

test("A178（X8）：知识四态统一为 可写 / 勉强 / 不能写 / 未定义", () => {
  assert.deepEqual(Object.values(CELL_STATES).map((s) => s.label), ["可写", "勉强", "不能写", "未定义"]);
});
