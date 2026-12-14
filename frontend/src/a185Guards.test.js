// issue 1426（A185 第 1 批 BS05/BS20b/BS21）：防回归的 lint 式检查（node --test）。
// 结构守卫（A196 #1440 核对）：全仓 lint 式扫描（裸 catch、UTC 截串）；按源码文本断言是有意的，行为测试替代不了。
// 1) 不许裸 .catch(() => {})：要么同一行写“// 可忽略：理由”，要么用 useFails + LoadFail 把失败和“空”分开。
// 2) 不许用 UTC 截串当日期/时间：toISOString().slice(…)、x.slice(0, 16).replace("T", …)、.replace("T", " ").slice(…)，
//    new Date(x).toLocaleString()（随浏览器时区），一律用 localDate.js 的 fmtTime / bjDay / bjToday（北京时间）。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";

const ROOT = new URL(".", import.meta.url).pathname.replace(/^\/([A-Za-z]:)/, "$1");
function files(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? files(join(dir, e.name))
      : /\.jsx?$/.test(e.name) && !/\.test\.jsx?$/.test(e.name) ? [join(dir, e.name)] : []);
}
const LINES = files(ROOT).flatMap((f) => readFileSync(f, "utf8").split("\n")
  .map((l, i) => ({ at: `${f.slice(ROOT.length).replaceAll("\\", "/")}:${i + 1}`, l })));

test("没有裸 .catch(() => {})（除非同行写明“可忽略：理由”）", () => {
  const bad = LINES.filter(({ l }) => /\.catch\(\s*\(\s*\w*\s*\)\s*=>\s*\{\s*\}\s*\)/.test(l) && !/\/\/ 可忽略：\S/.test(l));
  assert.deepEqual(bad.map((x) => x.at), []);
});

test("不用 UTC 截串当日期或时间（localDate.js 自身除外）", () => {
  const bad = LINES.filter(({ at, l }) => !at.startsWith("localDate.js:") && !/^\s*\/\//.test(l)
    && (/toISOString\(\)\s*\.\s*(slice|substring|substr)\(/.test(l)
      || /\.slice\(\s*\d+\s*,\s*1[0-9]\s*\)\s*\.replace\(\s*["']T["']/.test(l)
      || /\.replace\(\s*["']T["']\s*,\s*["'] ["']\s*\)\s*\.slice\(/.test(l)
      || /new Date\([^)]*\)\.toLocale(String|DateString|TimeString)\(/.test(l)
      || /(_at|At|\.at|_cited)\)?\??\.slice\(\s*0\s*,\s*1[06]\s*\)/.test(l)));
  assert.deepEqual(bad.map((x) => x.at), []);
});
