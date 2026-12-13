// e2e 共用：测试账号只取环境变量，不写死口令；动态码用 Node 标准库现算（#1109 role-walk、#1127 作业指导书用例共用）。
//   TEST_ACCOUNT_<角色>_USERNAME / _PASSWORD / _TOTP_SECRET（Base32）或 _TOTP（现成动态码）
// #1386：后端拒绝重复使用的时间步（totp_replay）。role-walk 与作业指导书套件并行时会用同一账号，
// 连续重跑也会落在同一 30 秒里，所以动态码在登录时现算，并按“账号 × 时间步”在临时目录建占位文件，跨进程只用一次。
import { createHash, createHmac } from "node:crypto";
import { mkdirSync, openSync, closeSync, readdirSync, unlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const STEP_MS = 30000;
const MARGIN_MS = 5000; // 时间步剩不到这么多就用下一步，免得本请求晚到、被别的进程先提交的下一步顶成重放
const CLAIM_DIR = join(tmpdir(), "cp-e2e-totp");

// RFC 6238 TOTP（30 秒、6 位、SHA-1）
export function totp(secret, now = Date.now()) {
  const alpha = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of secret.replace(/[\s=]/g, "").toUpperCase()) bits += alpha.indexOf(c).toString(2).padStart(5, "0");
  const key = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const msg = Buffer.alloc(8);
  msg.writeBigUInt64BE(BigInt(Math.floor(now / STEP_MS)));
  const h = createHmac("sha1", key).update(msg).digest();
  const o = h[h.length - 1] & 15;
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1e6).padStart(6, "0");
}

// 只读环境变量，不在加载时算码（加载到登录之间可能隔几分钟，码会过期）
export function account(key, env = process.env) {
  const p = `TEST_ACCOUNT_${key}_`;
  const user = env[`${p}USERNAME`], pass = env[`${p}PASSWORD`];
  const secret = env[`${p}TOTP_SECRET`] || "", code = secret ? "" : env[`${p}TOTP`] || "";
  return user && pass && (secret || code) ? { user, pass, secret, code } : null;
}

// 领一个本账号没用过的时间步；O_EXCL 建文件保证并行进程不会领到同一步。用户名只以哈希落盘
export function claimStep(user, now = Date.now(), dir = CLAIM_DIR) {
  mkdirSync(dir, { recursive: true });
  const id = createHash("sha256").update(user).digest("hex").slice(0, 16);
  let step = Math.floor(now / STEP_MS);
  if ((step + 1) * STEP_MS - now < MARGIN_MS) step += 1;
  for (;; step += 1) {
    try {
      closeSync(openSync(join(dir, `${id}-${step}`), "wx"));
      break;
    } catch (e) {
      if (e.code !== "EEXIST") throw e;
    }
  }
  for (const f of readdirSync(dir)) {
    const s = Number(f.split("-")[1]);
    if (f.startsWith(`${id}-`) && s < step - 20) try { unlinkSync(join(dir, f)); } catch { /* 别的进程已删 */ }
  }
  return step;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 现领一步、等到该步开始再算码；返回动态码
async function freshCode(acct) {
  if (!acct.secret) return acct.code;
  const step = claimStep(acct.user);
  const wait = step * STEP_MS - Date.now();
  if (wait > 0) await sleep(wait + 200);
  return totp(acct.secret, step * STEP_MS + 1000);
}

// 登录页填表；expect 由调用方传入，本文件不引 @playwright/test，node --test 也能加载。
// 被拒（停在 /login）时用下一步的新码再试一次：兜住人工或别的机器刚用过这一步的情况；失败一次远低于锁定阈值
export async function login(page, acct, expect) {
  for (let attempt = 1; ; attempt += 1) {
    await page.goto("/login");
    await page.getByLabel("用户名").fill(acct.user);
    await page.getByLabel("口令").fill(acct.pass);
    await page.getByLabel(/动态码/).fill(await freshCode(acct));
    await page.getByRole("button", { name: "登录" }).click();
    if (attempt >= 2 || !acct.secret) break;
    const left = await page.waitForURL((u) => !/^\/login/.test(u.pathname), { timeout: 10000 }).then(() => true, () => false);
    if (left || !(await page.getByRole("alert").count())) break;
  }
  await expect(page).not.toHaveURL(/\/login/);
}
