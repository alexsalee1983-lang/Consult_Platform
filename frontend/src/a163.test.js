// 六期 A163：视觉与可访问性细节——次要文字对比度、表格横向滚动容器、可点击行键盘可达、页头统一、链接编码。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));
const THEME = readFileSync(join(SRC, "theme.css"), "utf8");

function jsxFiles(dir = SRC, out = []) {
  for (const n of readdirSync(dir)) {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) jsxFiles(p, out);
    else if (n.endsWith(".jsx") && !n.includes(".test.")) out.push(p);
  }
  return out;
}
const FILES = jsxFiles().map((p) => ({ p: p.slice(SRC.length + 1), s: readFileSync(p, "utf8") }));

function hexVar(name) {
  const m = THEME.match(new RegExp(`${name}:\\s*#([0-9a-fA-F]{6})`));
  assert.ok(m, `theme.css 缺 ${name}`);
  return m[1];
}
function lum(hex) {
  const c = [0, 2, 4].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((x) => (x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
function ratio(a, b) {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

test("次要文字 --tx3 在四层底色上对比度都 ≥ 4.5（WCAG AA）", () => {
  const tx3 = hexVar("--tx3");
  for (const bg of ["--obs", "--s1", "--s2", "--s3"]) {
    const r = ratio(tx3, hexVar(bg));
    assert.ok(r >= 4.5, `--tx3 在 ${bg} 上对比度 ${r.toFixed(2)} < 4.5`);
  }
});

test("theme.css 定义 .tbl-wrap 横向滚动容器", () => {
  assert.match(THEME, /\.tbl-wrap\s*\{[^}]*overflow-x:\s*auto/);
});

test("全站每个 <table> 都套在 .tbl-wrap 里", () => {
  const bad = [];
  for (const { p, s } of FILES) {
    const lines = s.split("\n");
    lines.forEach((ln, i) => {
      if (!/<table[\s>]/.test(ln)) return;
      const prev = lines.slice(Math.max(0, i - 2), i).join("\n");
      if (!/className="tbl-wrap"/.test(prev)) bad.push(`${p}:${i + 1}`);
    });
  }
  assert.deepEqual(bad, [], `未套横向滚动容器的表格：${bad.join("，")}`);
  assert.ok(!FILES.some(({ s }) => /style=\{\{\s*overflowX:\s*"auto"\s*\}\}/.test(s)), "表格外层改用 .tbl-wrap，不再写内联 overflowX");
});

test("可点击表格行有 tabIndex 和键盘处理", () => {
  const bad = [];
  for (const { p, s } of FILES) {
    for (const m of s.matchAll(/<tr\b/g)) {
      const tag = s.slice(m.index, m.index + 400).split(/<td|<th|<\/tr/)[0];   // 行标签本身（可能跨行）
      if (/onClick/.test(tag) && (!/tabIndex/.test(tag) || !/onKeyDown/.test(tag))) bad.push(p);
    }
  }
  assert.deepEqual(bad, [], `可点击行不能用键盘操作：${bad.join("，")}`);
});

test("页头统一用 PageHeader，TopBar 别名已删", () => {
  const users = FILES.filter(({ s }) => /\bTopBar\b/.test(s)).map(({ p }) => p);
  assert.deepEqual(users, [], `仍在用 TopBar：${users.join("，")}`);
});

test("ProjectLayout 内层不再重复 .content", () => {
  const s = FILES.find(({ p }) => p.endsWith("ProjectPages.jsx")).s;
  assert.ok(!/<div className="content">/.test(s));
});

test("跳转项目的链接对项目代号做 encodeURIComponent", () => {
  const bad = [];
  for (const { p, s } of FILES) {
    for (const m of s.matchAll(/to=\{`\/project\/\$\{([^}]+)\}/g)) {
      if (!/encodeURIComponent/.test(m[1])) bad.push(`${p}：${m[1]}`);
    }
  }
  assert.deepEqual(bad, [], bad.join("，"));
});
