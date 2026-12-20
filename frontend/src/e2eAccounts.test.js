// #1386：e2e 登录偶发停在 /login 的根因是动态码时间步被重复使用（后端判 totp_replay）。
// 这里钉住 e2e/accounts.js 的约定：动态码在登录时现算，同一账号同一时间步跨进程只发一次。
import assert from "node:assert/strict";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { LATE_MS, account, claimStep, totp, usableAt } from "../e2e/accounts.js";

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

test("从当前步 + 1 起领：测试机实测当前步常已被用掉，后端接受 +1 步", () => {
  const dir = mkdtempSync(join(tmpdir(), "e2e-totp-"));
  const now = 1_000_000 * 30_000 + 1_000;
  assert.equal(claimStep("soppm", now, dir), 1_000_001);
  assert.equal(usableAt(1_000_001), 1_000_000 * 30_000 + LATE_MS); // 本步开始后再等 LATE_MS，防提交晚于领步落到后端窗外
});

test("同一账号同一时间步只领一次，第二次领下一步且要等后端能收", () => {
  const dir = mkdtempSync(join(tmpdir(), "e2e-totp-"));
  const now = 1_000_000 * 30_000 + 1_000;
  assert.equal(claimStep("soppm", now, dir), 1_000_001);
  assert.equal(claimStep("soppm", now, dir), 1_000_002);
  assert.equal(usableAt(1_000_002), 1_000_001 * 30_000 + LATE_MS);
  assert.equal(claimStep("sopother", now, dir), 1_000_001);
});

test("被拒后从更大的步领（from），不回头用已拒的步", () => {
  const dir = mkdtempSync(join(tmpdir(), "e2e-totp-"));
  const now = 1_000_000 * 30_000 + 1_000;
  assert.equal(claimStep("soppm", now, dir, 1_000_005), 1_000_005);
  assert.equal(claimStep("soppm", now, dir, 0), 1_000_001);
});
