// 六期 #2564：v10.2 版面门禁（总成附录 H.3、2.13）。在种子数据的真实平台上逐页抽版面签名，与 e2e/v102-layout.json（演示 v10.2 抽出）比。
// 按页开关在 e2e/v102-layout.pages.json：enforce=true 的页有差异即失败；false 的页只写差异报告，不判失败。
// 报告：frontend/e2e/out/v102-layout-diff.json / .md（CI 产物 v102-layout-diff）。账号只取环境变量（TEST_ACCOUNT_<as>_*），没配的页 skip。
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";
import { account, login } from "./accounts.js";
import { HOVER_KINDS, HOVER_PROBE, diffSig, grabSig, probeAccordion, probeHover } from "./layoutSig.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const CFG = JSON.parse(readFileSync(join(HERE, "v102-layout.pages.json"), "utf8"));
const DEMO = JSON.parse(readFileSync(join(HERE, "v102-layout.json"), "utf8"));
const PROJECT = process.env.E2E_PROJECT || "BANK-A";
const OUT = join(HERE, "out");
const PAGES = join(OUT, "v102-layout");
const ctxs = {};

// 每页一份结果文件再汇总：某页门禁失败后 Playwright 换新 worker 续跑，模块内变量会丢
function write(key, r) {
  mkdirSync(PAGES, { recursive: true });
  writeFileSync(join(PAGES, `${key}.json`), JSON.stringify(r, null, 1));
  const report = {};
  for (const k of Object.keys(CFG.pages)) if (readdirSync(PAGES).includes(`${k}.json`)) report[k] = JSON.parse(readFileSync(join(PAGES, `${k}.json`), "utf8"));
  writeFileSync(join(OUT, "v102-layout-diff.json"), JSON.stringify(report, null, 1));
  const md = ["# v10.2 版面对比（issue 2564）", "", "| 页 | 负责 | 门禁 | 差异 | 保留平台 |", "|---|---|---|---|---|"];
  for (const [k, r] of Object.entries(report)) md.push(`| ${r.name}（${k}） | ${r.owner} | ${r.enforce ? "开" : "只报告"} | ${r.skip ? "未测：" + r.skip : r.diffs.length} | ${r.kept?.length || 0} |`);
  for (const [k, r] of Object.entries(report)) if (r.diffs?.length) md.push("", `## ${r.name}（${k}）`, ...r.diffs.map((x) => `- ${x}`));
  writeFileSync(join(OUT, "v102-layout-diff.md"), md.join("\n") + "\n");
}

async function pageAs(browser, key) {
  if (!ctxs[key]) {
    const acct = account(key);
    if (!acct) return null;
    const ctx = await browser.newContext({ viewport: CFG.viewport, reducedMotion: "reduce", ignoreHTTPSErrors: true, baseURL: test.info().project.use.baseURL });
    const page = await ctx.newPage();
    await login(page, acct, expect);
    ctxs[key] = page;
  }
  return ctxs[key];
}

test.afterAll(async () => {
  for (const p of Object.values(ctxs)) await p.context().close();
});

for (const [key, p] of Object.entries(CFG.pages)) {
  test(`v10.2 版面 · ${p.name}${p.enforce ? "" : "（只报告）"}`, async ({ browser }) => {
    test.setTimeout(5 * 60 * 1000);
    const r = { name: p.name, owner: p.owner, enforce: p.enforce, route: p.route.replace("{P}", PROJECT), diffs: [] };
    const page = await pageAs(browser, p.as);
    if (!page) {
      r.skip = `未配置 TEST_ACCOUNT_${p.as}_*`;
      write(key, r);
      test.skip(true, r.skip);
    }
    await page.goto(r.route, { waitUntil: "load" });
    await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
    await page.waitForTimeout(800);   // 等各面板接口回来、图表画完
    const sc = CFG.scopes[p.scope || "page"];
    const g = sc.groups ? "app" : "";
    const sig = await page.evaluate(grabSig, { root: sc.app, exclude: sc.exclude, groups: g, hoverKinds: HOVER_KINDS, probe: HOVER_PROBE })
      .catch((e) => ({ error: String(e).slice(0, 200) }));
    if (!sig.error) {
      sig.hover = await probeHover(page, sig.hover);
      sig.accordion = await probeAccordion(page, sc.app, g);
    }
    const { diffs, kept } = diffSig(DEMO.pages[key], sig);
    Object.assign(r, { diffs, kept, app: sig });
    write(key, r);
    test.info().annotations.push({ type: "版面差异", description: `${diffs.length} 条` });
    if (p.enforce) expect(diffs, `${p.name} 与演示 v10.2 版面不一致`).toEqual([]);
  });
}
