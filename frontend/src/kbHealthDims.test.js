// 六期 A64：知识健康热力格的显示口径（数据来自 GET /api/kb/health-dims，后端 app/kb/health_dims.py）
import { test } from "node:test";
import assert from "node:assert/strict";
import { cellState, cellTitle, missingLabel, blockTexts, rateTone, cellKey, parseCellKey } from "./kbHealthDims.js";

const DIMS = { enough: 41, fresh: 97, reliable: 62 };

test("格子状态：绿够写、橙有短板、红把握不大、红带原因为不能写、na 不需要", () => {
  assert.deepEqual(cellState({ status: "green", score: 92 }), { kind: "green", label: "够写", cls: "hc-g" });
  assert.equal(cellState({ status: "orange", score: 70 }).label, "能写，有短板");
  assert.equal(cellState({ status: "red", red_level: "weak", score: 30 }).label, "能写但把握不大");
  const b = cellState({ status: "red", red_level: "blocked", score: 41 });
  assert.equal(b.kind, "blocked");
  assert.equal(b.label, "⛔不能写");
  assert.equal(cellState({ status: "na" }).label, "不需要");
  assert.equal(cellState(undefined).kind, "na");
});

test("缺什么：检查点、判断工具、公司实践分开说", () => {
  assert.deepEqual(missingLabel("SOC.ORG.01.a"), { control: "SOC.ORG.01", what: "检查点 a" });
  assert.deepEqual(missingLabel("SOC.MON.02:评分锚定"), { control: "SOC.MON.02", what: "判断工具 评分锚定" });
  assert.deepEqual(missingLabel("SOC.MON.02:公司实践"), { control: "SOC.MON.02", what: "公司实践" });
});

test("不能写的原因：近期项目要用的必填缺、依据作废", () => {
  const t = blockTexts({ blocked_reasons: ["recent_required_missing", "void_basis"], required_missing_count: 2,
    void_basis: ["SOC.MON.01"] });
  assert.deepEqual(t, ["近期项目要用的必填检查点缺 2 项", "所引依据已废止或被替代：SOC.MON.01"]);
  assert.deepEqual(blockTexts({ status: "green" }), []);
});

test("悬停文字列三维与缺几项", () => {
  const s = cellTitle("SOC", "安全监测与运营", { status: "red", red_level: "blocked", score: 41, worst: "enough", dims: DIMS,
    required_missing_count: 2 });
  assert.equal(s, "SOC × 安全监测与运营 · ⛔不能写 41\n够不够 41 · 新不新 97 · 靠不靠谱 62\n必填缺 2 项");
  assert.equal(cellTitle("SOC", "供应链与外包", { status: "na" }), "SOC × 供应链与外包 · 不需要");
});

test("近期可写率配色与格子定位参数", () => {
  assert.equal(rateTone(84), "ok");
  assert.equal(rateTone(62), "amber");
  assert.equal(rateTone(38), "crim");
  assert.equal(rateTone(null), "");
  assert.equal(cellKey("SOC", "MON"), "SOC:MON");
  assert.deepEqual(parseCellKey("SOC:MON"), ["SOC", "MON"]);
  assert.equal(parseCellKey(null), null);
  assert.equal(parseCellKey("bad"), null);
});
