// 六期 A159：界面约定的 lint 式检查（node --test）。
// 结构守卫（A196 #1440 核对）：全仓界面约定 lint 式扫描；按源码文本断言是有意的，行为测试替代不了。
// 1) 不用浏览器原生 window.confirm / prompt，改用 kit 的 askConfirm（ConfirmDialog）。
// 2) EmptyState 必须写出下一步：要么有正文（children），要么带 action。
// 3) 加载态统一用 <Loading/>，不再自写“加载中…”。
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
const SRC = files(ROOT).map((f) => [f.slice(ROOT.length), readFileSync(f, "utf8")]);

test("src 里不出现 window.confirm / window.prompt", () => {
  const bad = SRC.flatMap(([f, s]) => s.split("\n").map((l, i) => [f, i + 1, l])
    .filter(([, , l]) => /\bwindow\.(confirm|prompt)\s*\(/.test(l) || /(^|[^.\w])(confirm|prompt)\s*\(\s*["`]/.test(l)));
  assert.deepEqual(bad.map(([f, n]) => `${f}:${n}`), []);
});

// 取出每个 <EmptyState 开始标签（按花括号深度找结尾），自闭合的必须带 action
function emptyTags(s) {
  const out = [];
  for (let i = s.indexOf("<EmptyState"); i >= 0; i = s.indexOf("<EmptyState", i + 1)) {
    let depth = 0, j = i;
    for (; j < s.length; j++) {
      const c = s[j];
      if (c === "{") depth++;
      else if (c === "}") depth--;
      else if (c === ">" && depth === 0) break;
    }
    out.push({ tag: s.slice(i, j + 1), selfClosing: s[j - 1] === "/", line: s.slice(0, i).split("\n").length });
  }
  return out;
}

test("EmptyState 必须写出下一步（正文或 action）", () => {
  const bad = SRC.flatMap(([f, s]) => emptyTags(s)
    .filter((t) => t.selfClosing && !/\baction=/.test(t.tag)).map((t) => `${f}:${t.line}`));
  assert.deepEqual(bad, []);
});

test("加载态只在 common.jsx 的 Loading 里写", () => {
  const bad = SRC.filter(([f]) => !f.endsWith("common.jsx")).flatMap(([f, s]) => s.split("\n")
    .map((l, i) => [i + 1, l]).filter(([, l]) => /加载中…/.test(l) && !/^\s*\/\//.test(l)).map(([n]) => `${f}:${n}`));
  assert.deepEqual(bad, []);
});

// #1192 知识中心走查：知识中心各页（pages/Kb*.jsx）的列表空态统一用 kit 的 EmptyState，不再手写 <div className="sub">没有…</div>；说明句不是空态的，正文前加 {/* …非空态 */} 注释豁免
test("知识中心页的列表空态用 EmptyState", () => {
  const bad = SRC.filter(([f]) => /(^|[\\/])pages[\\/]Kb[^\\/]*\.jsx$/.test(f)).flatMap(([f, s]) => s.split("\n")
    .map((l, i) => [i + 1, l]).filter(([, l]) => /(\?|:|return|&&)\s*<div className="sub">[^<{]*(没有|暂无)/.test(l))
    .map(([n]) => `${f}:${n}`));
  assert.deepEqual(bad, []);
});
