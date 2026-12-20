// e2e 共用：测试账号只取环境变量，不写死口令；动态码用 Node 标准库现算（#1109 role-walk、#1127 作业指导书用例共用）。
//   TEST_ACCOUNT_<角色>_USERNAME / _PASSWORD / _TOTP_SECRET（Base32）或 _TOTP（现成动态码）
// #1386：后端拒绝重复使用的时间步（totp_replay）。role-walk 与作业指导书套件并行时会用同一账号，
// 连续重跑也会落在同一 30 秒里，所以动态码在登录时现算，并按“账号 × 时间步”在临时目录建占位文件，跨进程只用一次。
// 后端接受当前步 ±1，且只认比上次成功更大的步：当前步常已被冒烟或人工用掉（测试机实测当前步 401、下一步 200），
// 所以从“当前步 + 1”起领，被拒就领更大的步再试。
import { createHash, createHmac } from "node:crypto";
import { mkdirSync, openSync, closeSync, readdirSync, unlinkSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const STEP_MS = 30000;
const LEAD = 1; // 后端最多接受比当前步大 1 的码
const MAX_ATTEMPTS = 3; // 远低于锁定阈值（login_max_failures=5）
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

// 领一个本账号没用过的时间步（不小于“当前步 + 1”和 from）；O_EXCL 建文件保证并行进程不会领到同一步。用户名只以哈希落盘
export function claimStep(user, now = Date.now(), dir = CLAIM_DIR, from = 0) {
  mkdirSync(dir, { recursive: true });
  const id = createHash("sha256").update(user).digest("hex").slice(0, 16);
  for (let step = Math.max(Math.floor(now / STEP_MS) + LEAD, from); ; step += 1) {
    try {
      closeSync(openSync(join(dir, `${id}-${step}`), "wx"));
    } catch (e) {
      if (e.code !== "EEXIST") throw e;
      continue;
    }
    for (const f of readdirSync(dir)) {
      const s = Number(f.split("-")[1]);
      if (f.startsWith(`${id}-`) && s < step - 20) try { unlinkSync(join(dir, f)); } catch { /* 别的进程已删 */ }
    }
    return step;
  }
}

// 领到的步最早何时能提交：后端当前步到 step - LEAD 才收
export const LATE_MS = 8000; // 再领一步再等 8 秒：登录提交可能晚于领步，+2 会落到后端 ±1 窗外（实测 bad_totp）

export function usableAt(step) {
  return (step - LEAD) * STEP_MS + LATE_MS;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 现领一步（比上次被拒的大），必要时等到后端能收再算码；返回 { code, step }
async function freshCode(acct, from) {
  if (!acct.secret) return { code: acct.code, step: 0 };
  const step = claimStep(acct.user, Date.now(), CLAIM_DIR, from);
  const wait = usableAt(step) - Date.now();
  if (wait > 0) await sleep(wait + 500);
  return { code: totp(acct.secret, step * STEP_MS + 1000), step };
}

// 登录页填表；expect 由调用方传入，本文件不引 @playwright/test，node --test 也能加载。
// 被拒（停在 /login）时领更大的步再试，最多 MAX_ATTEMPTS 次：兜住人工、冒烟或别的机器已用过这一步的情况
export async function login(page, acct, expect) {
  let from = 0;
  for (let attempt = 1; ; attempt += 1) {
    const { code, step } = await freshCode(acct, from);
    from = step + 1;
    await page.goto("/login");
    await page.getByLabel("账号").fill(acct.user);
    await page.getByLabel("口令").fill(acct.pass);
    await page.getByLabel(/动态码/).fill(code);
    await page.getByRole("button", { name: "登录" }).click();
    if (attempt >= MAX_ATTEMPTS || !acct.secret) break;
    // 先等页面稳定（任一网络请求/URL 变化后），避免页面关闭或导航竞态下 count() 抛错把整条用例拖到超时
    const left = await page.waitForURL((u) => !/^\/login/.test(u.pathname), { timeout: 10000 })
      .then(() => true, () => false);
    if (left) break;
    const alerted = await page.getByRole("alert").count().catch(() => 0);
    if (!alerted) break;
  }
  await expect(page).not.toHaveURL(/\/login/);
}
