// #1393：CSP 去 style-src 'unsafe-inline' 后，CodeMirror 注入的 <style> 要带 nginx 按请求下发的 nonce
import { test } from "node:test";
import assert from "node:assert/strict";
import { cspNonce } from "./cspNonce.js";

const docWith = (content) => ({
  querySelector: (sel) => (sel === 'meta[name="csp-nonce"]' && content !== null ? { content } : null),
});

test("读出 nginx 换好的 nonce", () => {
  assert.equal(cspNonce(docWith("0f3a9c2b7d1e4f6a8b0c2d4e6f8a0b1c")), "0f3a9c2b7d1e4f6a8b0c2d4e6f8a0b1c");
});

test("占位符未替换（vite 开发服务器）或缺 meta 时返回空串", () => {
  assert.equal(cspNonce(docWith("__CSP_NONCE__")), "");
  assert.equal(cspNonce(docWith(null)), "");
  assert.equal(cspNonce(undefined), "");
});

test("只接受 CSP nonce 合法字符，防止被注入额外属性", () => {
  assert.equal(cspNonce(docWith('abc" onload="x')), "");
});
