// 六期 A184（issue 1425）：错误上报不带原文、草稿存取与过期、站内跳转拦截判定
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  DRAFT_PREFIX, DRAFT_TTL_MS, clearAllLocalDrafts, clearLocalDraft, componentFromStack, errorReport, hashMessage,
  loadLocalDraft, makeReporter, routeTemplate, saveLocalDraft, shouldIntercept,
} from "./resilience.js";

function memStore() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k),
    key: (i) => [...m.keys()][i] ?? null, get length() { return m.size; } };
}

test("路由模板：项目代号、数字、中文、长串都不出现", () => {
  assert.equal(routeTemplate("/project/BANK-A-2026/n3-report?d=D3"), "/project/:code/n3-report");
  assert.equal(routeTemplate("/chat/GRID-B"), "/chat/:code");
  assert.equal(routeTemplate("/kb/card/law"), "/kb/card/:kind");
  assert.equal(routeTemplate("/kb/items/12345/客户"), "/kb/items/:id/:id");
  assert.equal(routeTemplate("/"), "/");
});

test("错误报告只有四个字段，消息是哈希", () => {
  const r = errorReport("render", new Error("BANK-A 口令 abc123 出错"), "DocEditor", "/project/BANK-A/n3-report");
  assert.deepEqual(Object.keys(r).sort(), ["component", "kind", "message_hash", "route"]);
  assert.match(r.message_hash, /^[0-9a-f]{16}$/);
  assert.equal(r.route, "/project/:code/n3-report");
  assert.ok(!JSON.stringify(r).includes("BANK-A") && !JSON.stringify(r).includes("口令"));
  assert.equal(errorReport("error", "x", "坏 名字").component, "");
  assert.equal(hashMessage("a"), hashMessage("a"));
  assert.notEqual(hashMessage("a"), hashMessage("b"));
});

test("组件名取 componentStack 第一帧", () => {
  assert.equal(componentFromStack("\n    at Boom (http://x/a.js:1:2)\n    at div"), "Boom");
  assert.equal(componentFromStack("Boom@http://x/a.js:1:2"), "Boom");
  assert.equal(componentFromStack(""), "");
});

test("上报去重并限量", async () => {
  const sent = [];
  const report = makeReporter((b) => sent.push(b), 2);
  const a = { kind: "error", message_hash: "aaaaaaaa", route: "/" };
  assert.equal(report(a), true);
  assert.equal(report(a), false);
  report({ ...a, message_hash: "bbbbbbbb" });
  assert.equal(report({ ...a, message_hash: "cccccccc" }), false);
  await Promise.resolve();
  assert.equal(sent.length, 2);
});

test("草稿：存、取、过期、清除、退出全清", () => {
  const s = memStore();
  saveLocalDraft("sec:BANK-A:D3:1", { body: "草稿" }, 1000, s);
  assert.deepEqual(loadLocalDraft("sec:BANK-A:D3:1", 2000, s), { value: { body: "草稿" }, at: 1000 });
  assert.equal(loadLocalDraft("sec:BANK-A:D3:1", 1000 + DRAFT_TTL_MS + 1, s), null);
  assert.equal(s.getItem(`${DRAFT_PREFIX}sec:BANK-A:D3:1`), null);
  saveLocalDraft("a", "1", 1, s);
  clearLocalDraft("a", s);
  assert.equal(loadLocalDraft("a", 2, s), null);
  saveLocalDraft("b", "1", 1, s);
  s.setItem("cp.editor", "new");
  clearAllLocalDrafts(s);
  assert.equal(s.length, 1);
  assert.equal(s.getItem("cp.editor"), "new");
});

test("站内跳转拦截判定", () => {
  const here = new URL("http://h/project/BANK-A/n3-report?d=D3");
  const a = (href, attrs = {}) => ({ href, target: attrs.target || "", hasAttribute: (n) => n in attrs });
  const click = { button: 0 };
  assert.equal(shouldIntercept(click, a("/my-tasks"), here), true);
  assert.equal(shouldIntercept(click, a("/project/BANK-A/n3-report?d=D3"), here), false);
  assert.equal(shouldIntercept(click, a("http://other/x"), here), false);
  assert.equal(shouldIntercept({ button: 0, ctrlKey: true }, a("/my-tasks"), here), false);
  assert.equal(shouldIntercept(click, a("/x", { target: "_blank" }), here), false);
  assert.equal(shouldIntercept(click, a("/x", { download: "" }), here), false);
});
