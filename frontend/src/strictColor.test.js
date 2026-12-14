// 六期 A160：一色一义（54-v4 配色图例，12-07 第 5、9 条）——紫只表示严格档。
// 结构守卫（A196 #1440 核对）：全仓一色一义扫描；按源码文本断言是有意的，行为测试替代不了。
// 严格档标识（档位徽标、严格档提示条、仅现场使用）用紫；会议、已冻结、签署、推断、角色等其他含义不再用紫。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname, relative } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));

function files(dir) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) return files(p);
    return /\.(jsx?|css)$/.test(n) && !/\.test\.jsx?$/.test(n) ? [p] : [];
  });
}

const VIO = /(^|[^\w-])c-v([^\w-]|$)|--vio\b|note-vio/;
const STRICT_CTX = /strict|严格|local_only|仅现场/;

test("严格保护徽标用紫（c-v）", () => {
  const api = readFileSync(join(SRC, "api.js"), "utf8");
  assert.match(api, /strict:\s*\{\s*label:\s*"严格保护",\s*cls:\s*"c-v"\s*\}/);
});

test("紫只用于严格档：theme.css 定义之外，用到紫的行都必须是严格档语境", () => {
  const bad = [];
  for (const f of files(SRC)) {
    const rel = relative(SRC, f).replaceAll("\\", "/");
    readFileSync(f, "utf8").split("\n").forEach((line, i) => {
      if (!VIO.test(line)) return;
      if (rel === "theme.css" && /^\s*(--vio:|\.c-v\s*\{|\.note-vio\s*\{)/.test(line)) return;
      if (STRICT_CTX.test(line)) return;
      bad.push(`${rel}:${i + 1}`);
    });
  }
  assert.deepEqual(bad, []);
});

test("严格档提示条用紫色 note-vio，不用琥珀", () => {
  const bad = [];
  for (const f of files(SRC)) {
    readFileSync(f, "utf8").split("\n").forEach((line, i) => {
      if (/note-amber">严格档/.test(line)) bad.push(`${relative(SRC, f)}:${i + 1}`);
    });
  }
  assert.deepEqual(bad, []);
});
