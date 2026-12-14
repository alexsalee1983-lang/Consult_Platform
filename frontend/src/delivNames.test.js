// 六期 #920：界面文案不出现 D1～D8（对应 #910 第 13 项）。扫 src 下非测试源码，去注释后找紧挨中文的 D1～D8。
// 结构守卫（A196 #1440 核对）：全仓文案扫描（D1～D8）；按源码文本断言是有意的，行为测试替代不了。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { DELIV_NAME, delivName } from "./delivNames.js";

const SRC = new URL(".", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
const files = (dir) => readdirSync(dir).flatMap((n) => {
  const p = join(dir, n);
  if (statSync(p).isDirectory()) return files(p);
  return /\.(jsx?|mjs)$/.test(n) && !/\.test\./.test(n) ? [p] : [];
});
const strip = (s) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`\\])\/\/.*$/gm, "$1");
const VISIBLE = /[一-鿿（“、：]\s*D[1-8](?!\d)|(?<![\w/])D[1-8](?!\d)\s*[一-鿿（）、+·]/;

test("界面源码里没有紧挨中文的 D1～D8", () => {
  const hits = [];
  for (const f of files(SRC)) {
    strip(readFileSync(f, "utf8")).split("\n").forEach((line, i) => {
      if (VISIBLE.test(line)) hits.push(`${f.slice(SRC.length)}:${i + 1}: ${line.trim().slice(0, 80)}`);
    });
  }
  assert.deepEqual(hits, []);
});

test("中文名：标题优先，没有标题用通用名，永不退回内部编号", () => {
  assert.equal(delivName("D4", "现状评估报告"), "现状评估报告");
  assert.equal(delivName("D4"), "差距分析报告");
  assert.equal(delivName("D9", ""), "交付件");
  assert.ok(Object.values(DELIV_NAME).every((n) => !/D\d|[①-㉑]/.test(n)));
});
