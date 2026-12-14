// 六期 G12 版本自证：比对规则（node --test）
import assert from "node:assert/strict";
import { test } from "node:test";
import { shortSha, versionMismatch } from "./version.js";

test("提交号不同才提示刷新，dev / unknown 不提示", () => {
  assert.equal(versionMismatch("abc1234", "abc1234"), false);
  assert.equal(versionMismatch("abc1234", "def5678"), true);
  assert.equal(versionMismatch("dev", "def5678"), false);
  assert.equal(versionMismatch("abc1234", "unknown"), false);
  assert.equal(versionMismatch("abc1234", undefined), false);
});

test("显示短提交号", () => {
  assert.equal(shortSha("0123456789abcdef"), "0123456");
  assert.equal(shortSha("dev"), "dev");
  assert.equal(shortSha(""), "dev");
});
