// 六期 A126：浅色纸面 / 投屏令牌（取值以示意 39 为准），以及“除 theme.css 外不写十六进制色值”的检查。
// 结构守卫（A196 #1440 核对）：theme.css 令牌取值断言；按源码文本断言是有意的，行为测试替代不了。
// JS/JSX 里的色值已由 eslint.config.js 的 no-restricted-syntax 规则拦（npm run lint，CI 跑）；这里补 CSS 文件，并防该规则被删。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));
const THEME = readFileSync(join(SRC, "theme.css"), "utf8");

const H = "#";   // 色值拆开写，免得本文件自己被 eslint 的色值规则拦
const PAPER = {
  "--paper": "f5f3ee", "--paper-tx": "1d2127", "--paper-tx2": "5a6270",
  "--paper-ln": "dcd7cd", "--paper-th": "ebe7df", "--paper-ac": "0e7490",
};

function block(css, selector) {
  const i = css.indexOf(selector);
  if (i < 0) return "";
  let depth = 0;
  for (let j = css.indexOf("{", i); j < css.length; j++) {
    if (css[j] === "{") depth++;
    if (css[j] === "}" && --depth === 0) return css.slice(i, j + 1);
  }
  return "";
}

test("theme.css 定义纸面令牌一组，取值与示意 39 一致", () => {
  for (const [name, val] of Object.entries(PAPER)) {
    assert.match(THEME, new RegExp(`${name}:\\s*${H}${val};`, "i"), `${name} 应为 ${H}${val}`);
  }
});

test("纸面令牌只作用于 .paper 容器：暗色主界面令牌不变、.paper 规则只用令牌", () => {
  assert.match(THEME, /--obs: #0a0d12;/);
  assert.match(THEME, /color-scheme: dark;/);
  const paperRules = THEME.split("\n").filter((l) => /^\.paper\b/.test(l.trim()));
  assert.ok(paperRules.length > 0, "应有 .paper 规则");
  for (const l of paperRules) assert.doesNotMatch(l, /#[0-9a-f]{3,8}\b/i, `.paper 规则不写色值：${l}`);
  assert.match(block(THEME, ".paper {"), /background: var\(--paper\)/);
  assert.match(block(THEME, ".paper {"), /color: var\(--paper-tx\)/);
});

test("打印时纸面容器同样生效，且只打印纸面", () => {
  const p = block(THEME, "@media print");
  assert.ok(p, "应有 @media print");
  assert.match(p, /\.paper/);
  assert.match(p, /visibility: hidden/);
});

// 除 theme.css 外不出现十六进制色值。CSS 注释不算。
const HEX = /#(?:[0-9a-f]{3}|[0-9a-f]{4}|[0-9a-f]{6}|[0-9a-f]{8})\b/i;
const cssHits = (name, css) => css.replace(/\/\*[\s\S]*?\*\//g, "").split("\n")
  .flatMap((l, i) => (HEX.test(l) ? [`${name}:${i + 1}: ${l.trim()}`] : []));

function walk(dir) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    return statSync(p).isDirectory() ? walk(p) : [p];
  });
}

test("检查本身：抓得到 CSS 里的色值，放过注释", () => {
  assert.equal(cssHits("x", `.a { border: 1px solid ${H}12abef; }`).length, 1);
  assert.equal(cssHits("x", `.a { color: ${H}fff; }`).length, 1);
  assert.equal(cssHits("x", `/* ${H}696 */ .a { color: var(--tx); }`).length, 0);
});

test("除 theme.css 外的 CSS 不写十六进制色值", () => {
  const files = walk(SRC).filter((p) => p.endsWith(".css") && !p.endsWith("theme.css"));
  assert.deepEqual(files.flatMap((p) => cssHits(p.slice(SRC.length + 1), readFileSync(p, "utf8"))), [], "颜色只用 theme.css 令牌");
});

test("JS/JSX 的色值规则仍在 eslint 配置里（复用，不另写）", () => {
  const cfg = readFileSync(join(SRC, "..", "eslint.config.js"), "utf8");
  assert.match(cfg, /no-restricted-syntax/);
  assert.match(cfg, /Literal\[value=\$\{COLOR\}\]/);
  assert.match(cfg, /TemplateElement\[value\.raw=\$\{COLOR\}\]/);
});
