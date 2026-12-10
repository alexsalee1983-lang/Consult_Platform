// 六期 A141 知识全景的纯逻辑（深浅、跳健康总览、累计线、环形、查询串）；node --test 直接跑
import { test } from "node:test";
import assert from "node:assert/strict";
import { gapsLink, healthLink, linePoints, panoramaQuery, ringDash, shade, NO_BASIS, FORBIDDEN_WORDS } from "./kbPanorama.js";

test("单色深浅只随条数变：0 条不着色，最多的最深，不分红绿", () => {
  assert.equal(shade(0, 10), 0);
  assert.equal(shade(10, 10), 90);
  assert.ok(shade(1, 10) > 0 && shade(1, 10) < shade(5, 10));
  assert.equal(shade(3, 0), 0);
});

test("看够不够：产品视图跳健康总览同格，统一本体跳健康总览首页", () => {
  assert.equal(healthLink("product", "SOC", "MON"), "/kb/health?cell=SOC%3AMON");
  assert.equal(healthLink("ontology", null, "MON"), "/kb/health");
  assert.equal(gapsLink("product", "SOC", "MON"), "/kb/gaps?cell=SOC%3AMON");   // #1150 D22
  assert.equal(gapsLink("ontology", null, "MON"), "/kb/gaps");
});

test("90 天累计线：点数与数据一致，最后一点在右端，最高点在顶端", () => {
  const pts = linePoints([{ n: 0 }, { n: 5 }, { n: 10 }], 100, 40).split(" ");
  assert.equal(pts.length, 3);
  assert.equal(pts[2], "100,0");
  assert.equal(pts[0], "0,40");
  assert.equal(linePoints([], 100, 40), "");
});

test("环形：按百分比给描边长度", () => {
  const [len, circ] = ringDash(50, 10);
  assert.ok(Math.abs(len - circ / 2) < 1e-9);
  assert.equal(ringDash(150, 10)[0], ringDash(100, 10)[0]);
});

test("查询串：现状不带日期；对照某日带 as_of；产品视图带产品；空值不带", () => {
  assert.equal(panoramaQuery({ view: "ontology", industry: "", region: "" }), "view=ontology");
  assert.equal(panoramaQuery({ view: "product", product: "SOC", asOf: "2026-11-01", industry: "银行" }),
    "view=product&product=SOC&industry=%E9%93%B6%E8%A1%8C&as_of=2026-11-01");
});

test("行业参考提示语与资质边界禁用词", () => {
  assert.equal(NO_BASIS, "只提示，不作依据");
  assert.ok(FORBIDDEN_WORDS.includes("测评结论") && FORBIDDEN_WORDS.includes("认证结论"));
});
