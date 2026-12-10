// #1127 测试机发现：KbOpsMetrics 调已删的 api.kbStats，单测把 api 整体 mock 掉没发现，真浏览器才抛 TypeError。
// 静态扫一遍：src 下（测试文件除外）每处 api.xxx( 调用，api.js 里都必须有这个封装。
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "vitest";
import { api } from "./api.js";

const SRC = join(process.cwd(), "src");
const files = (d) => readdirSync(d).flatMap((f) => {
  const p = join(d, f);
  return statSync(p).isDirectory() ? files(p) : /\.jsx?$/.test(f) && !/\.test\.jsx?$/.test(f) ? [p] : [];
});

test("页面调用的 api.xxx 在 api.js 里都存在", () => {
  const missing = [];
  for (const f of files(SRC)) {
    for (const m of readFileSync(f, "utf8").replace(/^\s*\/\/.*$/gm, "").matchAll(/\bapi\.(\w+)\(/g)) {
      if (typeof api[m[1]] !== "function") missing.push(`${f.slice(SRC.length + 1)}: api.${m[1]}`);
    }
  }
  expect(missing).toEqual([]);
});
