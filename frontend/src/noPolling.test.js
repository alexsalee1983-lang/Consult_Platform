// 六期 A198（issue 1442）结构守卫：页面不再用定时器轮询取数，后台进度一律经单一推送通道（push.js）。
// 按源码文本断言是有意的（全仓扫描），行为另见 push.test.jsx。
// 例外：搜索框防抖（250 毫秒后取一次）、现场记录的锁心跳（续锁，不是取数）。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname, relative } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));
const ALLOWED = new Set(["components/GlobalSearch.jsx", "components/OnsiteRecord.jsx"]);
const TIMER_FETCH = /set(?:Interval|Timeout)\([^;]*\b(?:load[A-Za-z]*|poll|api\.)/;

function files(dir = SRC, out = []) {
  for (const f of readdirSync(dir)) {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) files(p, out);
    else if (/\.(js|jsx)$/.test(f) && !/\.test\./.test(f)) out.push(p);
  }
  return out;
}

test("页面不用定时器轮询取数（3 秒轮询已由推送通道替代）", () => {
  const bad = files().flatMap((p) => {
    const rel = relative(SRC, p).replaceAll("\\", "/");
    if (ALLOWED.has(rel)) return [];
    return readFileSync(p, "utf8").split("\n").map((l, i) => (TIMER_FETCH.test(l) ? `${rel}:${i + 1}` : null)).filter(Boolean);
  });
  assert.deepEqual(bad, []);
});
