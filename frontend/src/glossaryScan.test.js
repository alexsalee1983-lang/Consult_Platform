// 六期 A194（#1438）：禁词扫描扩到整个 frontend/src，词表机读自 docs/术语表.md（C27 唯一词表）。
// 结构守卫（A196 #1440 核对）：全仓禁词扫描；按源码文本断言是有意的，行为测试替代不了。
// 解析方法与 backend/tests/test_glossary.py 的 load_glossary() 一致；范围“界面”“全仓”的禁用旧词都扫前端。
// 只扫界面会显示的文字：测试文件、注释不扫；v4Terms.js 是禁词清单本身，不扫。
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";

const SRC = dirname(fileURLToPath(import.meta.url));
const GLOSSARY = join(SRC, "..", "..", "docs", "术语表.md");
const HEADER = "编号|类别|标准用词|禁用旧词|范围|说明";
// 含禁用旧词但不是旧说法的固定搭配：问候语“下午好”不是时间写法（T19 只管日期时间）
const ALLOW = ["下午好"];

export function loadGlossary(text = readFileSync(GLOSSARY, "utf8")) {
  const rows = [];
  let inTable = false;
  for (const line of text.split(/\r?\n/)) {
    const cells = line.startsWith("|") ? line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()) : null;
    if (cells && cells.join("|") === HEADER) { inTable = true; continue; }
    if (!inTable) continue;
    if (!cells) { inTable = false; continue; }
    if (/^[-:\s]*$/.test(cells.join(""))) continue;
    const split = (c) => (c === "" || c === "—" ? [] : c.split("、").map((w) => w.trim()).filter(Boolean));
    rows.push({ id: cells[0], terms: split(cells[2]), banned: split(cells[3]), scope: cells[4] });
  }
  return rows;
}

function sources(dir = SRC) {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    if (statSync(p).isDirectory()) return sources(p);
    return /\.jsx?$/.test(f) && !/\.test\./.test(f) && f !== "v4Terms.js" ? [p] : [];
  });
}
const code = (s) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/(^|[^:"'`\\])\/\/.*$/gm, "$1");

test("术语表能机读，且禁用旧词覆盖第五节 #1～#3 的旧说法", () => {
  const rows = loadGlossary();
  assert.ok(rows.length >= 20);
  const banned = rows.flatMap((r) => r.banned);
  for (const w of ["严格档", "标准档", "深度档", "咨询业务负责人", "待审阅", "执行中", "安全咨询平台", "商机"]) assert.ok(banned.includes(w), w);
});

test("前端界面文字（注释除外）不出现术语表禁用旧词", () => {
  const words = [...new Set(loadGlossary().filter((r) => r.scope === "界面" || r.scope === "全仓").flatMap((r) => r.banned))];
  const hits = [];
  for (const p of sources()) {
    code(readFileSync(p, "utf8")).split("\n").forEach((line, i) => {
      const l = ALLOW.reduce((s, a) => s.replaceAll(a, ""), line);
      for (const w of words) if (l.includes(w)) hits.push(`${relative(SRC, p).replaceAll("\\", "/")}:${i + 1} ${w}`);
    });
  }
  assert.deepEqual(hits, []);
});

test("同一状态全平台同一中文：交付件状态、运行状态只在 api.js、角色名只在 auth.jsx 定义中文", () => {
  // 状态字典二选一取“前端单一常量”：DELIV_STATUS / RUN_STATUS（api.js）、ROLE_NAMES（auth.jsx），其他文件只引用
  const HOME = { drafting: "api.js", not_started: "api.js", waiting: "api.js", project_lead: "auth.jsx", knowledge_admin: "auth.jsx" };
  const re = /\b(drafting|not_started|waiting|project_lead|knowledge_admin):\s*[{["]\s*(?:label:\s*)?"?[一-鿿]/g;
  const dup = [];
  for (const p of sources()) {
    const f = relative(SRC, p).replaceAll("\\", "/");
    for (const m of code(readFileSync(p, "utf8")).matchAll(re)) if (HOME[m[1]] !== f) dup.push(`${f} ${m[1]}`);
  }
  assert.deepEqual(dup, []);
});
