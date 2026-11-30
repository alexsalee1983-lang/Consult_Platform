// 五期 A23 资料上传体验：失败原因中文、能否一键重试、机密级拦截只给类别和操作提示，不回显原文
import assert from "node:assert/strict";
import { test } from "node:test";
import { failReason, preCheck } from "./uploadQueue.js";

const err = (status, detail, message = "") => Object.assign(new Error(message), { status, detail });

test("网络中断、服务忙、编号冲突可重试", () => {
  assert.equal(failReason(err(0, "网络中断，文件没有传完")).retry, true);
  assert.equal(failReason(err(502, null, "HTTP 502")).retry, true);
  assert.match(failReason(err(502, null, "HTTP 502")).reason, /服务暂时不可用/);
  assert.equal(failReason(err(429, null)).retry, true);
  assert.equal(failReason(err(409, "证据编号分配冲突，请重试")).retry, true);
});

test("重复、过大、格式不支持不可重试，原因用接口给的中文", () => {
  const dup = failReason(err(409, "这份资料已经上传过（证据编号 D-003）", "这份资料已经上传过（证据编号 D-003）"));
  assert.equal(dup.retry, false);
  assert.match(dup.reason, /已经上传过/);
  const big = failReason(err(413, "文件超过 20MB", "文件超过 20MB"));
  assert.equal(big.retry, false);
  assert.match(big.hint, /拆分|压缩/);
  assert.equal(failReason(err(403, "无权限", "无权限")).retry, false);
});

test("机密级拦截：只列类别和操作提示，不带片段", () => {
  const detail = { blocked: true, summary: "发现机密级内容：口令、IP 地址，文件没有保存",
    findings: [{ kind: "password", label: "口令", excerpt: "pass****" }, { kind: "ip", label: "IP 地址", excerpt: "10.*.*.*" },
      { kind: "password", label: "口令", excerpt: "pwd****" }] };
  const r = failReason(err(422, detail, detail.summary));
  assert.equal(r.retry, false);
  assert.equal(r.blocked, true);
  assert.deepEqual(r.categories, ["口令", "IP 地址"]);
  assert.match(r.hint, /删去|另存/);
  assert.doesNotMatch(JSON.stringify(r), /\*\*\*\*|10\.\*/);
});

test("上传前检查：格式和大小不符的直接标失败，不发请求", () => {
  assert.equal(preCheck({ name: "a.docx", size: 10 }, ".docx,.pdf", 1024), null);
  assert.match(preCheck({ name: "a.exe", size: 10 }, ".docx,.pdf", 1024).reason, /不支持/);
  assert.match(preCheck({ name: "A.PDF", size: 2048 }, ".docx,.pdf", 1024).reason, /超过/);
});
