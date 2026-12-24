// 六期 #2163（总成 6.0 第 6 条）：知识中心公用列表纯函数——本地索引搜索（300 行 ≤100ms）、分页 50 行、筛选进地址。
import { test } from "node:test";
import assert from "node:assert/strict";
import { buildIndex, KB_PAGE, pageOf, readList, searchIndex, writeList } from "./kbList.js";

const ROWS = Array.from({ length: 300 }, (_, i) => ({ id: `KB-${String(i + 1).padStart(6, "0")}`, title: i === 137 ? "虚拟 BANK-A 日志留存做法" : `虚拟条目 ${i + 1}`, domain: i % 2 ? "MON" : "GOV" }));
const text = (r) => `${r.id} ${r.title} ${r.domain}`;

test("搜索：空格分词全命中、不分大小写、空词返回全部", () => {
  const idx = buildIndex(ROWS, text);
  assert.deepEqual(searchIndex(idx, "bank-a 日志").map((r) => r.id), ["KB-000138"]);
  assert.equal(searchIndex(idx, "  ").length, 300);
  assert.equal(searchIndex(idx, "mon").length, 150);
  assert.equal(searchIndex(idx, "mon 不存在").length, 0);
  assert.deepEqual(buildIndex(null, text), []);
});

test("搜索耗时：300 行建索引 + 连续 20 次查询，每次 ≤100ms", () => {
  const t0 = performance.now();
  const idx = buildIndex(ROWS, text);
  assert.ok(performance.now() - t0 <= 100);
  for (const q of ["k", "kb-0001", "虚拟", "mon", "日志 留存", "gov 条目 3", "x", "KB-000300", "虚拟 条目", "BANK"].concat(Array(10).fill("条目"))) {
    const t = performance.now();
    searchIndex(idx, q);
    assert.ok(performance.now() - t <= 100, `查询“${q}”超过 100ms`);
  }
});

test("分页：每页 50 行、越界夹到首末页、from/to", () => {
  assert.equal(KB_PAGE, 50);
  assert.deepEqual((({ page, pages, from, to, total }) => ({ page, pages, from, to, total }))(pageOf(ROWS, "2")), { page: 2, pages: 6, from: 51, to: 100, total: 300 });
  assert.equal(pageOf(ROWS, "99").page, 6);
  assert.equal(pageOf(ROWS, "x").rows.length, 50);
  assert.deepEqual((({ page, pages, from, to }) => ({ page, pages, from, to }))(pageOf([], "3")), { page: 1, pages: 1, from: 0, to: 0 });
});

test("地址：带前缀读写；改搜索 / 筛选回第 1 页；默认筛选与第 1 页不写进地址；其他参数保留", () => {
  const p = new URLSearchParams("tab=x&eq=V7&ef=all&ep=3");
  assert.deepEqual(readList(p, "e", "open"), { q: "V7", f: "all", p: "3" });
  assert.deepEqual(readList(new URLSearchParams(""), "e", "open"), { q: "", f: "open", p: "" });
  assert.equal(writeList(p, "e", { q: "V8" }, "open").toString(), "tab=x&eq=V8&ef=all");
  assert.equal(writeList(p, "e", { f: "open" }, "open").toString(), "tab=x&eq=V7");
  assert.equal(writeList(p, "e", { p: 1 }, "open").toString(), "tab=x&eq=V7&ef=all");
  assert.equal(writeList(new URLSearchParams(""), "", { p: 2 }).toString(), "p=2");
});
