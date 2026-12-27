// issue 2031：e2e 登录按钮 click 等“稳定”超时，疑登录页入场动画（lg-rise）；
// e2e 下统一开 reducedMotion，登录页即不播动画（theme.css 的 prefers-reduced-motion 规则），不改界面样式。
import assert from "node:assert/strict";
import test from "node:test";
import config from "../playwright.config.js";

test("playwright 配置开启 reducedMotion", () => {
  assert.equal(config.use.reducedMotion, "reduce");
});
