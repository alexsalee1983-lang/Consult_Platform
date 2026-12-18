// issue 1586（v10 域详情）：控制项状态环、各层条数条都取真数，不写死
import { test } from "node:test";
import assert from "node:assert/strict";
import { domainChapters, domainLayers } from "./kbPanorama.js";

test("domainLayers：各层条数按控制项合计，层序按全景 layers", () => {
  const controls = [{ cells: { 外部公共: 3, 公司方法: 1, 行业参考: 2 } }, { cells: { 外部公共: 1, 公司实践: 4 } }];
  assert.deepEqual(domainLayers(controls, ["外部公共", "公司方法", "公司实践", "行业参考"]),
    [{ layer: "外部公共", n: 4 }, { layer: "公司方法", n: 1 }, { layer: "公司实践", n: 4 }, { layer: "行业参考", n: 2 }]);
});

test("domainChapters：本域各产品章节状态合计；没有该域返回 null", () => {
  const ov = { cells: [
    { product: "DSM", domains: { SOC: { writable: 3, weak: 1, blocked: 0 }, IRE: { writable: 1 } } },
    { product: "PIP", domains: { SOC: { writable: 2, weak: 0, blocked: 2, undefined: 5 } } },
  ] };
  assert.deepEqual(domainChapters(ov, "SOC"), { writable: 5, weak: 1, blocked: 2 });
  assert.equal(domainChapters(ov, "XXX"), null);
  assert.equal(domainChapters(null, "SOC"), null);
});
