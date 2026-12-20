// 六期 A200（issue 1444）：列表页保存视图、密度、批量操作的纯函数。
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  applyView, batchResult, rangeKeys, loadDensity, loadViews, pickState, removeView, runBatch, saveDensity, saveView, toggleKey, VIEW_MAX, viewQuery,
} from "./listTools.js";

function mem() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)) };
}

test("视图：同名覆盖、新的排前、最多 VIEW_MAX 个、空名不存、按账号页面分开", () => {
  const s = mem();
  saveView("u1.audit", "近七天", "from=1", s);
  saveView("u1.audit", " 拒绝 ", "result=denied", s);
  saveView("u1.audit", "近七天", "from=2", s);
  assert.deepEqual(loadViews("u1.audit", s), [{ name: "近七天", q: "from=2" }, { name: "拒绝", q: "result=denied" }]);
  assert.deepEqual(saveView("u1.audit", "   ", "x=1", s).length, 2);
  assert.deepEqual(loadViews("u2.audit", s), []);
  for (let i = 0; i < VIEW_MAX + 3; i++) saveView("u1.users", `v${i}`, `q=${i}`, s);
  assert.equal(loadViews("u1.users", s).length, VIEW_MAX);
  assert.deepEqual(removeView("u1.audit", "拒绝", s), [{ name: "近七天", q: "from=2" }]);
});

test("视图：存储坏了或没有存储也不报错", () => {
  const s = mem();
  s.setItem("cp.views.u1.x", "{坏");
  assert.deepEqual(loadViews("u1.x", s), []);
  assert.deepEqual(loadViews("u1.x", null), []);
  assert.deepEqual(saveView("u1.x", "a", "q=1", null), [{ name: "a", q: "q=1" }]);
});

test("viewQuery 只取本页筛选、顺序稳定；applyView 只替换本页筛选，其他参数保留", () => {
  const p = new URLSearchParams("status=x&focus=7&role=r&q=");
  assert.equal(viewQuery(p, ["role", "status", "q"]), "role=r&status=x");
  assert.equal(applyView(p, ["role", "status", "q"], "q=abc&evil=1").toString(), "focus=7&q=abc");
});

test("密度：只认 compact，其余一律舒适", () => {
  const s = mem();
  assert.equal(loadDensity(s), "cozy");
  assert.equal(saveDensity("compact", s), "compact");
  assert.equal(loadDensity(s), "compact");
  assert.equal(saveDensity("huge", s), "cozy");
});

test("选择与批量：半选 / 全选；逐个执行，失败不影响其他并单列", async () => {
  let p = new Set();
  assert.equal(pickState(p, [1, 2]), "none");
  p = toggleKey(p, 1);
  assert.equal(pickState(p, [1, 2]), "some");
  p = toggleKey(toggleKey(p, 2), 9);
  assert.equal(pickState(p, [1, 2]), "all");
  assert.equal(pickState(toggleKey(p, 1), [1, 2]), "some");
  const order = [];
  const res = await runBatch(["a", "b", "c"], async (x) => { order.push(x); if (x === "b") throw new Error("已锁定"); });
  assert.deepEqual(order, ["a", "b", "c"]);
  assert.deepEqual(batchResult("停用", res), { verb: "停用", ok: 2, fail: ["b（已锁定）"] });
  assert.deepEqual(batchResult("启用", { ok: [1], fail: [] }), { verb: "启用", ok: 1, fail: [] });
  // issue 1762：Shift+点击区间选，两端都含，方向无关
  assert.deepEqual([...rangeKeys(new Set([1]), [1, 2, 3, 4], 3, 0, true)].sort(), [1, 2, 3, 4]);
  assert.deepEqual([...rangeKeys(new Set([1, 2, 3, 4]), [1, 2, 3, 4], 1, 2, false)].sort(), [1, 4]);
});
