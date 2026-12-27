// 登录测试账号 → 我的项目 → 虚拟项目 BANK-A 的驾驶舱（示意 35；54 v4 统一叫驾驶舱），全程浏览器无 console error、无未捕获异常。
// 账号来自 CI 随机生成的 .env（E2E_USER / E2E_PASS），动态码由 CI 在新的 30 秒窗口里算好传入（E2E_TOTP）。
import { expect, test } from "@playwright/test";

test("登录 → 我的项目 → 驾驶舱", async ({ page }) => {
  const errors = [];
  await page.goto("/login");
  await page.getByLabel("账号").fill(process.env.E2E_USER);
  await page.getByLabel("口令").fill(process.env.E2E_PASS);
  await page.getByLabel(/动态码/).fill(process.env.E2E_TOTP);
  await page.getByRole("button", { name: "登录" }).click();
  await expect(page).not.toHaveURL(/\/login/);
  // 登录前 /api/auth/me 返回 401 属预期，从登录后开始收集
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  page.on("pageerror", (e) => errors.push(String(e)));

  await page.goto("/projects");
  await expect(page.getByRole("heading", { name: "项目列表", level: 1 })).toBeVisible();
  await page.locator('a.pjn[href="/project/BANK-A"]').click();   // 项目卡片
  await expect(page.getByRole("heading", { level: 1 })).toContainText("驾驶舱");
  await page.waitForTimeout(3000);   // 等驾驶舱各面板的接口都回来
  expect(errors).toEqual([]);
});

// #1393：CSP 不放 style-src 'unsafe-inline'；index.html 的 nonce 与本次响应头一致；页面无 CSP 违规
test("CSP 头与 nonce、跨源隔离头", async ({ page }) => {
  await page.addInitScript(() => {
    window.__cspViolations = [];
    document.addEventListener("securitypolicyviolation", (e) => window.__cspViolations.push(`${e.violatedDirective} ${e.blockedURI}`));
  });
  const resp = await page.goto("/login");
  const h = resp.headers();
  const csp = h["content-security-policy"];
  expect(csp).not.toContain("unsafe-inline");
  const nonce = /style-src 'self' 'nonce-([0-9a-f]{32})'/.exec(csp)?.[1];
  expect(nonce).toBeTruthy();
  expect(await page.locator('meta[name="csp-nonce"]').getAttribute("content")).toBe(nonce);
  expect(h["cross-origin-resource-policy"]).toBe("same-origin");
  expect(h["cross-origin-embedder-policy"]).toBe("require-corp");
  await expect(page.getByLabel("账号")).toBeVisible();
  expect(await page.evaluate(() => window.__cspViolations)).toEqual([]);
});
