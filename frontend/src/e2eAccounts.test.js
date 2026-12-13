// #1386：e2e 登录偶发停在 /login 的根因是动态码时间步被重复使用（后端判 totp_replay）。
// 这里钉住 e2e/accounts.js 的约定：动态码在登录时现算，同一账号同一时间步跨进程只发一次。
import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { account, claimStep, totp } from "../e2e/accounts.js";

const SECRET = "JBSWY3DPEHPK3PXP";
const env = { TEST_ACCOUNT_PM_USERNAME: "soppm", TEST_ACCOUNT_PM_PASSWORD: "x", TEST_ACCOUNT_PM_TOTP_SECRET: SECRET };

test("RFC 6238 参考值", () => {
  // RFC 6238 附录 B，SHA-1，T=59s → 94287082 取后 6 位
  const rfc = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"; // "12345678901234567890"
  assert.equal(totp(rfc, 59 * 1000), "287082");
});

test("account 不在加载时算码，只存密钥", () => {
  const a = account("PM", env);
  assert.equal(a.user, "soppm");
  assert.equal(a.secret, SECRET);
  assert.equal(a.code, "");
  assert.equal(account("LEAD", env), null);
  assert.equal(account("PM", { ...env, TEST_ACCOUNT_PM_TOTP_SECRET: "", TEST_ACCOUNT_PM_TOTP: "123456" }).code, "123456");
});

test("同一账号同一时间步只领一次，第二次领下一步", () => {
  const dir = mkdtempSync(join(tmpdir(), "e2e-totp-"));
  const now = 1_000_000 * 30_000 + 1_000; // 时间步开头
  assert.equal(claimStep("soppm", now, dir), 1_000_000);
  assert.equal(claimStep("soppm", now, dir), 1_000_001);
  assert.equal(claimStep("sopother", now, dir), 1_000_000);
});

test("时间步剩不到 5 秒就领下一步，免得请求晚到被后发的下一步顶成重放", () => {
  const dir = mkdtempSync(join(tmpdir(), "e2e-totp-"));
  assert.equal(claimStep("soppm", 1_000_000 * 30_000 + 26_000, dir), 1_000_001);
});
