// #1127：按角色注册作业指导书用例。一个角色登录一次（同一动态码不重复提交），用例串行；
// 结果落 e2e/out/sop-<角色>.json（已 gitignore），控制台只打一行：通过 / 失败 / 跳过计数与失败行编号。
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";
import { account, login } from "../accounts.js";
import { CASES } from "./cases.js";

const OUT_DIR = join(dirname(fileURLToPath(import.meta.url)), "..", "out");
const PROJECT = process.env.E2E_PROJECT || "BANK-A";

export function sopSuite(key, name) {
  test.describe(`作业指导书 · ${name}`, () => {
    test.describe.configure({ mode: "serial" });
    const acct = account(key);
    let page, extra = {};
    const result = { role: name, key, project: PROJECT, pass: [], fail: [], skip: [], notes: {} };

    test.beforeAll(async ({ browser }) => {
      if (!acct) return;
      page = await browser.newPage();
      await login(page, acct, expect);
    });
    test.afterAll(async () => {
      await page?.close();
      for (const p of Object.values(extra)) await p?.close();
      mkdirSync(OUT_DIR, { recursive: true });
      const out = join(OUT_DIR, `sop-${key}.json`);
      writeFileSync(out, JSON.stringify({ generated_at: new Date().toISOString(), ...result }, null, 2));
      console.log(`${name}：通过 ${result.pass.length} / 失败 ${result.fail.length} / 跳过 ${result.skip.length}`
        + `${result.fail.length ? `；失败行：${result.fail.join("、")}` : ""} → ${out}`);
    });
    // eslint-disable-next-line no-empty-pattern -- Playwright 要求第一个参数用对象解构
    test.afterEach(async ({}, info) => {
      const id = info.title.split(" ")[0];
      const bucket = info.status === "skipped" ? "skip" : info.status === info.expectedStatus ? "pass" : "fail";
      result[bucket].push(id);
    });

    for (const c of CASES[key]) {
      test(`${c.id} ${c.title}`, async ({ browser }) => {
        test.skip(!acct, `未配置 TEST_ACCOUNT_${key}_*，跳过`);
        // 打开一页：不被弹回登录页或首页、无错误态、无 5xx、非空白
        const open = async (route) => {
          const bad = [];
          const onResp = (r) => r.url().includes("/api/") && r.status() >= 500 && bad.push(`${r.status()} ${new URL(r.url()).pathname}`);
          page.on("response", onResp);
          await page.goto(route);
          await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
          page.off("response", onResp);
          const path = new URL(page.url()).pathname;
          expect(path, `${route} 被弹回`).not.toMatch(/^\/login/);
          if (route.split("?")[0] !== "/") expect(path, `${route} 死链：被兜底路由弹回首页`).not.toBe("/");
          await expect(page.locator("main [role=alert]"), `${route} 出现错误态`).toHaveCount(0);
          expect(bad, `${route} 接口 5xx`).toEqual([]);
          expect((await page.locator("main").innerText()).trim().length, `${route} 空白页`).toBeGreaterThan(1);
        };
        // 另一角色的已登录页（如非项目成员），没配账号返回 null
        const as = async (k) => {
          if (k in extra) return extra[k];
          const a = account(k);
          extra[k] = a ? await browser.newPage() : null;
          if (a) await login(extra[k], a, expect);
          return extra[k];
        };
        const note = (msg) => { result.notes[c.id] = msg; test.info().annotations.push({ type: "未验", description: msg }); };
        await c.run({ page, expect, project: PROJECT, open, as, note });
      });
    }
  });
}
