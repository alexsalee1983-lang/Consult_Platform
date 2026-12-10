// e2e 共用：测试账号只取环境变量，不写死口令；动态码用 Node 标准库现算（#1109 role-walk、#1127 作业指导书用例共用）。
//   TEST_ACCOUNT_<角色>_USERNAME / _PASSWORD / _TOTP_SECRET（Base32）或 _TOTP（现成动态码）
import { createHmac } from "node:crypto";

// RFC 6238 TOTP（30 秒、6 位、SHA-1）
export function totp(secret, now = Date.now()) {
  const alpha = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of secret.replace(/[\s=]/g, "").toUpperCase()) bits += alpha.indexOf(c).toString(2).padStart(5, "0");
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const msg = Buffer.alloc(8);
  msg.writeBigUInt64BE(BigInt(Math.floor(now / 30000)));
  const h = createHmac("sha1", key).update(msg).digest();
  const o = h[h.length - 1] & 15;
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1e6).padStart(6, "0");
}

export function account(key, env = process.env) {
  const p = `TEST_ACCOUNT_${key}_`;
  const user = env[`${p}USERNAME`], pass = env[`${p}PASSWORD`];
  const code = env[`${p}TOTP`] || (env[`${p}TOTP_SECRET`] ? totp(env[`${p}TOTP_SECRET`]) : "");
  return user && pass && code ? { user, pass, code } : null;
}

// 登录页填表；expect 由调用方传入，本文件不引 @playwright/test，node --test 也能加载
export async function login(page, acct, expect) {
  await page.goto("/login");
  await page.getByLabel("用户名").fill(acct.user);
  await page.getByLabel("口令").fill(acct.pass);
  await page.getByLabel(/动态码/).fill(acct.code);
  await page.getByRole("button", { name: "登录" }).click();
  await expect(page).not.toHaveURL(/\/login/);
}
