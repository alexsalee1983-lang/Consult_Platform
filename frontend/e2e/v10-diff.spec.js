// 六期 v10 对齐第 2 步（负责人 12-22 同意）：按身份登录，逐个 v10 落点抽平台实际元素，口径同 scripts/v10-inventory.cjs。
// 账号只取环境变量（同 role-walk）；没配账号的身份 skip。项目默认 BANK-A（E2E_PROJECT）。
// 结果：frontend/e2e/out/v10-app.json（已 gitignore），交统筹与 docs/v10元素清单.md 逐页比对出差异表。
import { existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { expect, test } from "@playwright/test";
import { account, login } from "./accounts.js";
import { P, WALK } from "../src/v10Walk.js";
import { DEMO_SKIP, PAGES, diffSig, judge } from "../src/v10Layout.js";
import { railSig, sigOf } from "./layoutProbe.js";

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

// ---------------------------------------------------------------------------------------------
// 六期 #2564：v10.2 版面自动对比门禁（总成附录 H.3 第 1 条）。演示 v10.2 与种子数据的真实平台逐页抽同一份版面签名
// （面板顺序与标题、栅格列比例、图表类型 data-ch、表格列头、可点元素悬停、同级 details 手风琴、工序栏只展开一个），
// 差异清单写 e2e/out/v10-layout.md（CI 附进 job 摘要）；页表与“保留平台”清单在 src/v10Layout.js 的 PAGES。
// 只在 V10_LAYOUT=1 时跑（CI compose job 单独一步，免与冒烟抢同一动态码）；V10_LAYOUT_STRICT=1 时未对齐的页也按差异拦。

const DEMO = process.env.V10_DEMO || join(dirname(fileURLToPath(import.meta.url)), "..", "..", "design", "screens", "60-全平台规划设计演示-v10.2.html");
const LAYOUT_OUT = join(dirname(fileURLToPath(import.meta.url)), "out", "v10-layout");
const APP_ROOT = "main.content, main";
const DEMO_ROOT = ".page.on";
const STRICT = process.env.V10_LAYOUT_STRICT === "1";
const layout = {};

// 各账号一个用例、可能在不同 worker 里跑：写之前并上盘上已有的别页结果，免得后跑的用例把先跑的覆盖掉（issue 2584）
function report() {
  let disk = {};
  try { disk = JSON.parse(readFileSync(`${LAYOUT_OUT}.json`, "utf8")); } catch { /* 首次写 */ }
  for (const [id, r] of Object.entries(disk)) if (!(id in layout)) layout[id] = r;
  const md = ["## v10.2 版面自动对比（issue 2564）", "", "| 页 | 强制 | 差异 | 未登记 | 过期保留 |", "|---|---|---|---|---|"];
  for (const [id, r] of Object.entries(layout)) md.push(`| ${id} | ${r.enforce ? "是" : "否"} | ${r.diffs.length} | ${r.fresh.length} | ${r.stale.length} |`);
  for (const [id, r] of Object.entries(layout)) {
    if (!r.diffs.length && !r.stale.length) continue;
    md.push("", `### ${id}（${r.route}）`, ...r.diffs.map((d) => `- ${r.fresh.includes(d) ? "" : "保留平台："}${d}`), ...r.stale.map((d) => `- 过期保留（差异已不存在，请从 keep 删掉）：${d}`));
  }
  mkdirSync(dirname(LAYOUT_OUT), { recursive: true });
  writeFileSync(`${LAYOUT_OUT}.json`, JSON.stringify(layout, null, 1));
  writeFileSync(`${LAYOUT_OUT}.md`, md.join("\n") + "\n");
}

test.describe("v10.2 版面对比", () => {
  test.use({ viewport: { width: 1600, height: 1000 } });   // 宽于演示与平台的堆叠断点（1300 / 1440），比并排时的列比例
  const byAcct = {};
  for (const p of PAGES) (byAcct[p.acct] = byAcct[p.acct] || []).push(p);
  for (const [key, pages] of Object.entries(byAcct)) {
    test(`v10.2 版面 · ${key} · ${pages.map((p) => p.id).join("、")}`, async ({ page, browser }) => {
      test.skip(process.env.V10_LAYOUT !== "1", "只在 V10_LAYOUT=1 时跑");
      test.skip(!existsSync(DEMO), `没有演示文件 ${DEMO}`);
      const acct = account(key);
      test.skip(!acct, `未配置 TEST_ACCOUNT_${key}_*`);
      test.setTimeout(25 * 60 * 1000);   // 演示 v10.2 单文件 670KB，每页抽签名约半分钟到一分钟
      const demo = await browser.newPage({ viewport: { width: 1600, height: 1000 }, reducedMotion: "reduce" });
      await demo.goto(pathToFileURL(DEMO).href, { waitUntil: "domcontentloaded" });
      await login(page, acct, expect);
      for (const p of pages) {
        let want, got;
        try {
          await demo.evaluate((r) => document.querySelector(`#v5Role button[data-role="${r}"]`)?.click(), p.role);   // 身份条可能收起，直接点 DOM
          await demo.evaluate((id) => window.v5Go(id), p.id);
          await demo.waitForTimeout(400);
          want = await sigOf(demo, DEMO_ROOT, DEMO_SKIP);
          await page.goto(p.route, { waitUntil: "load" });
          await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
          got = await sigOf(page, APP_ROOT, "");
          // issue 2617：页表 absent 列的旧块，页面根下找到一个记一个
          got.absent = await page.evaluate(({ root, sels }) => {
            const top = document.querySelector(root) || document.body;
            return sels.filter((x) => top.querySelector(x));
          }, { root: APP_ROOT, sels: p.absent || [] });
          if (p.rail) got.rail = await railSig(page);
        } catch (e) {
          // 抽取本身出错：记进差异清单（强制页照样拦），不让一页出错把其余页的对比带掉
          const diffs = [`抽取失败：${String(e).split(String.fromCharCode(10))[0].slice(0, 160)}`];
          const enforce = p.enforce || STRICT;
          layout[p.id] = { route: p.route, enforce, diffs, fresh: diffs, stale: [], pass: !enforce };
          report();
          expect.soft(enforce ? diffs : [], `${p.id}：抽取失败`).toEqual([]);
          continue;
        }
        const diffs = diffSig(want, got);
        const j = judge(diffs, { ...p, enforce: p.enforce || STRICT });
        layout[p.id] = { route: p.route, enforce: p.enforce || STRICT, diffs, ...j, demo: want, app: got };
        report();
        expect.soft(j.fresh, `${p.id}：未登记的版面差异`).toEqual(j.pass ? j.fresh : []);
        expect.soft(j.stale, `${p.id}：保留平台清单里已不存在的差异`).toEqual(j.pass ? j.stale : []);
      }
      await demo.close();
    });
  }
});
