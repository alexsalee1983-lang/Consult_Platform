// 六期 v10 对齐第 2 步（负责人 12-22 同意）：按身份登录，逐个 v10 落点抽平台实际元素，口径同 scripts/v10-inventory.cjs。
// 账号只取环境变量（同 role-walk）；没配账号的身份 skip。项目默认 BANK-A（E2E_PROJECT）。
// 结果：frontend/e2e/out/v10-app.json（已 gitignore），交统筹与 docs/v10元素清单.md 逐页比对出差异表。
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";
import { account, login } from "./accounts.js";
import { P, WALK } from "../src/v10Walk.js";

// 演示身份 → 测试账号（知识管理员暂无专用账号，用知识专家账号看；审计员优先 TEST_ACCOUNT_AUDITOR_*，没配时退回负责人账号）
const ROLES = [["gw", "CONSULTANT"], ["pm", "PM"], ["ex", "KB_EXPERT"], ["km", "KB_EXPERT"], ["ld", "LEAD"], ["sa", "SYSADMIN"], ["au", "AUDITOR", "LEAD"]];
const PROJECT = process.env.E2E_PROJECT || "BANK-A";
// issue 2033：严格保护页只有严格档项目才有内容，单独用严格档虚拟项目（默认 GRID-B）比
const STRICT_PROJECT = process.env.E2E_STRICT_PROJECT || "GRID-B";
const OUT = join(dirname(fileURLToPath(import.meta.url)), "out", "v10-app.json");
const res = {};

async function grab(page) {
  return page.evaluate(() => {
    const main = document.querySelector("main.content") || document.querySelector("main") || document.body;
    const vis = (e) => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
    const tx = (e) => (e.textContent || "").replace(/\s+/g, " ").trim().slice(0, 60);
    const q = (sel) => [...main.querySelectorAll(sel)].filter(vis);
    const uniq = (a) => [...new Set(a.filter(Boolean))];
    const inTabs = (e) => e.closest('.u-tabs,[role="tablist"],.u-seg,.fx-seg');
    const act = (e) => {
      const h = e.getAttribute("href");
      return tx(e) + (h ? " ⟶ " + h : e.disabled ? " ⟶ 禁用" : "");
    };
    return {
      url: location.pathname + location.search,
      h1: uniq(q("h1").map(tx)),
      panels: uniq(q("h2,h3,h4").map(tx)),
      tabs: uniq(q('.u-tabs,[role="tablist"]').map((g) => [...g.querySelectorAll('button,a,[role="tab"]')].filter(vis).map(tx).join("|"))),
      segs: uniq(q(".u-seg,.fx-seg").map((g) => [...g.querySelectorAll("button")].filter(vis).map(tx).join("|"))),
      buttons: uniq(q("button,a[href],[role=button]").filter((e) => !inTabs(e)).map(act)),
      charts: q("svg.ch,canvas,svg[role=img],.chart svg").length,
      tables: q("table").map((t) => [...t.querySelectorAll("th")].map(tx).join("|")).filter(Boolean),
      alerts: uniq(q('[role="alert"],.err').map(tx)),
    };
  });
}

for (const [role, key, alt] of ROLES) {
  test(`v10 对照 · ${role}`, async ({ page }) => {
    const acct = account(key) || (alt ? account(alt) : null);
    test.skip(!acct, `未配置 TEST_ACCOUNT_${key}_*`);
    test.setTimeout(20 * 60 * 1000);
    await login(page, acct, expect);
    for (const [id, to] of Object.entries(WALK)) {
      const route = to.replace(P, `/project/${id === "strict" ? STRICT_PROJECT : PROJECT}`);
      await page.goto(route, { waitUntil: "load" }).catch(() => {});
      await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
      const base = await grab(page).catch((e) => ({ error: String(e).slice(0, 200) }));
      const r = (res[id] = res[id] || { route, roles: {} });
      r.roles[role] = { base, tabs: {} };
      // 逐个页签点开再抽（只点主页签条第一组）
      const names = base.tabs?.[0] ? base.tabs[0].split("|") : [];
      for (const n of names) {
        const t = page.locator('main .u-tabs, main [role="tablist"]').first().getByText(n, { exact: true }).first();
        if (!(await t.count())) continue;
        await t.click().catch(() => {});
        await page.waitForLoadState("networkidle", { timeout: 8000 }).catch(() => {});
        r.roles[role].tabs[n] = await grab(page).catch((e) => ({ error: String(e).slice(0, 200) }));
      }
    }
    mkdirSync(dirname(OUT), { recursive: true });
    writeFileSync(OUT, JSON.stringify(res, null, 1));
  });
}
