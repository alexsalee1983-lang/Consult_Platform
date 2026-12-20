// 六期 #1092 走查工具（#1109）：按角色登录，遍历左栏、我的任务卡深链、面包屑与返回，逐页记录错误与耗时。
// 账号只取环境变量，不写死口令；某角色没配账号就 skip（CI 的 compose 冒烟不配这些变量，整份 skip）。
//   TEST_ACCOUNT_<角色>_USERNAME / _PASSWORD / _TOTP_SECRET（Base32，本机现算动态码）或 _TOTP（现成动态码）
//   角色：CONSULTANT 顾问、PM 项目经理、KB_EXPERT 知识专家、BIZ_OWNER 业务负责人、SYSADMIN 系统管理员、LEAD 负责人、OUTSIDER 非项目成员
// 其他：E2E_BASE_URL（playwright.config.js）、E2E_PROJECT（默认虚拟项目 BANK-A）、E2E_MAX_TASK_LINKS（默认 15）、E2E_MAX_PROJECT_PAGES（项目栏页面数上限，默认 40）
// 阈值沿用 M5 压测（loadtest/locustfile.py）：普通接口 API_P95_MS=1000、知识检索 SEARCH_P95_MS=2000、对话 CHAT_P95_MS=5000；
//   页面首屏与主要操作 E2E_PAGE_MS（默认 3000）。超阈值只标黄（warn）不失败；死链、越权、错误态/空白页、5xx、未捕获异常判失败。
// 结果：frontend/e2e/out/role-walk.json（已 gitignore），控制台打印 角色 × 路由 × 状态 × 耗时 汇总表。
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";
import { account, login } from "./accounts.js";

const ROLES = [
  ["CONSULTANT", "顾问"],
  ["PM", "项目经理"],
  ["KB_EXPERT", "知识专家"],
  ["BIZ_OWNER", "业务负责人"],
  ["SYSADMIN", "系统管理员"],
  ["LEAD", "负责人"],
  ["OUTSIDER", "非项目成员"],
];
const env = process.env;
const num = (k, d) => Number(env[k] || d);
const LIMIT = {
  api: num("API_P95_MS", 1000),
  search: num("SEARCH_P95_MS", 2000),
  chat: num("CHAT_P95_MS", 5000),
  page: num("E2E_PAGE_MS", 3000),
};
const PROJECT = env.E2E_PROJECT || "BANK-A";
const MAX_TASK_LINKS = num("E2E_MAX_TASK_LINKS", 15);
const MAX_PROJECT_PAGES = num("E2E_MAX_PROJECT_PAGES", 40);
const OUT = join(dirname(fileURLToPath(import.meta.url)), "out", "role-walk.json");

const limitFor = (url) => (/\/api\/kb\/search/.test(url) ? LIMIT.search : /\/api\/chat/.test(url) ? LIMIT.chat : LIMIT.api);
const rows = [];

// 打开一页（整页加载）：记首屏耗时、接口错误、控制台 error、错误态/空白页、是否被兜底路由弹回
async function visit(page, role, route, source) {
  const api = [], consoleErr = [], uncaught = [];
  const onResp = (r) => {
    const u = new URL(r.url());
    if (!u.pathname.startsWith("/api/")) return;
    const t = r.request().timing();
    const ms = t.responseEnd > 0 ? Math.round(t.responseEnd) : null;
    api.push({ path: u.pathname, status: r.status(), ms });
  };
  const onConsole = (m) => m.type() === "error" && consoleErr.push(m.text().slice(0, 200));
  const onErr = (e) => uncaught.push(String(e).slice(0, 200));
  page.on("response", onResp);
  page.on("console", onConsole);
  page.on("pageerror", onErr);
  const t0 = Date.now();
  let gotoErr = null;
  try {
    await page.goto(route, { waitUntil: "load" });
    await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
  } catch (e) {
    gotoErr = String(e).slice(0, 200);
  }
  const settled = Date.now() - t0;
  const nav = await page.evaluate(() => {
    const n = performance.getEntriesByType("navigation")[0];
    return n ? { dcl: Math.round(n.domContentLoadedEventEnd), load: Math.round(n.loadEventEnd) } : null;
  }).catch(() => null);
  const final = new URL(page.url()).pathname + new URL(page.url()).search;
  const state = await page.evaluate(() => {
    const main = document.querySelector("main.content") || document.querySelector("main") || document.body;
    // 错误态只认取数失败/报错框（.err，含 LoadFail）和“项目不存在”；其余 role="alert" 是业务横幅（如知识健康的
    // “依据层可用率低于 N%”），反映数据状况而非页面故障，只记提示不判失败。
    const isErr = (x) => x.closest(".err") || x.getAttribute("aria-label") === "项目不存在";
    const all = [...main.querySelectorAll('[role="alert"]')].filter((x) => x.textContent.trim());
    const cut = (xs) => xs.slice(0, 3).map((x) => x.textContent.trim().slice(0, 120));
    return { text: (main.innerText || "").trim().length, alert: cut(all.filter(isErr)), notice: cut(all.filter((x) => !isErr(x))) };
  }).catch(() => ({ text: 0, alert: [], notice: [] }));
  page.off("response", onResp);
  page.off("console", onConsole);
  page.off("pageerror", onErr);

  const want = route.split("?")[0];
  const fail = [], warn = [];
  if (gotoErr) fail.push(`打开失败：${gotoErr}`);
  if (/^\/login/.test(final) && want !== "/login") fail.push("被弹回登录页");
  else if (final.split("?")[0] === "/" && want !== "/") fail.push(`死链：被兜底路由弹回首页（${route}）`);
  if (state.text < 2) fail.push("空白页");
  if (state.alert.length) fail.push(`错误态：${state.alert.join(" | ")}`);
  if (uncaught.length) fail.push(`未捕获异常：${uncaught.join(" | ")}`);
  for (const a of api) {
    if (a.status >= 500) fail.push(`接口 ${a.status} ${a.path}`);
    else if (a.status === 403) fail.push(`越权：左栏/卡片可达但接口 403 ${a.path}`);
    else if (a.status >= 400 && !(a.status === 401 && a.path === "/api/auth/me")) warn.push(`接口 ${a.status} ${a.path}`);
    if (a.ms != null && a.ms > limitFor(a.path)) warn.push(`接口慢 ${a.path} ${a.ms}ms > ${limitFor(a.path)}ms`);
  }
  if (state.notice.length) warn.push(`业务提示：${state.notice.join(" | ")}`);
  if (consoleErr.length) warn.push(`控制台 error ${consoleErr.length} 条：${consoleErr.slice(0, 3).join(" | ")}`);
  const firstScreen = nav?.load || settled;
  if (firstScreen > LIMIT.page) warn.push(`首屏慢 ${firstScreen}ms > ${LIMIT.page}ms`);
  const row = {
    role, source, route, final, status: fail.length ? "失败" : warn.length ? "超阈值/告警" : "通过",
    first_screen_ms: firstScreen, settled_ms: settled, dcl_ms: nav?.dcl ?? null,
    api_count: api.length, api_slowest_ms: Math.max(0, ...api.map((a) => a.ms || 0)), fail, warn,
  };
  rows.push(row);
  return row;
}

// 面包屑与返回：点上一级面包屑（主要操作耗时），再浏览器返回，须回到原页
async function crumbAndBack(page, role, route) {
  const links = page.locator("main nav.crumbs a, main nav[aria-label='面包屑'] a");
  if (!(await links.count())) return;
  const from = new URL(page.url()).pathname;
  // 末级面包屑有时自指当前页（如 /project/<code> 页面包屑 BANK-A -> /project/BANK-A），
  // 点它不产生新历史条目，goBack 会回到进入前的页面，不能当“返回失败”。改用非自指的上一级链接。
  const n = await links.count();
  let link = null;
  for (let i = n - 1; i >= 0; i -= 1) {
    const cand = links.nth(i);
    const h0 = await cand.getAttribute("href");
    if (h0 && new URL(h0, page.url()).pathname !== from) { link = cand; break; }
  }
  if (!link) return;
  const href = await link.getAttribute("href");
  const t0 = Date.now();
  await link.click();
  await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
  const ms = Date.now() - t0;
  const landed = new URL(page.url()).pathname;
  await page.goBack();
  await page.waitForLoadState("networkidle", { timeout: 15000 }).catch(() => {});
  const back = new URL(page.url()).pathname;
  const fail = [], warn = [];
  if (landed.split("?")[0] === "/" && href !== "/") fail.push(`面包屑死链 ${href}`);
  if (back !== from) fail.push(`返回没回到原页：${back} ≠ ${from}`);
  if (ms > LIMIT.page) warn.push(`面包屑跳转慢 ${ms}ms > ${LIMIT.page}ms`);
  rows.push({
    role, source: "面包屑/返回", route: `${route} → ${href}`, final: back,
    status: fail.length ? "失败" : warn.length ? "超阈值/告警" : "通过",
    first_screen_ms: null, settled_ms: ms, dcl_ms: null, api_count: null, api_slowest_ms: null, fail, warn,
  });
}

const hrefs = (page, sel) => page.locator(sel).evaluateAll((as) => [...new Set(as.map((a) => a.getAttribute("href")).filter((h) => h && h.startsWith("/")))]);

test.describe("按角色走查", () => {
  test.describe.configure({ mode: "serial" });
  test.afterAll(() => {
    if (!rows.length) return;
    const summary = {
      generated_at: new Date().toISOString(), base_url: env.E2E_BASE_URL || "http://localhost:8080", project: PROJECT, limits: LIMIT,
      totals: { 通过: 0, "超阈值/告警": 0, 失败: 0 },
    };
    for (const r of rows) summary.totals[r.status] += 1;
    mkdirSync(dirname(OUT), { recursive: true });
    writeFileSync(OUT, JSON.stringify({ ...summary, rows }, null, 2));
    const lines = rows.map((r) => `${r.role}\t${r.source}\t${r.route}\t${r.status}\t${r.first_screen_ms ?? r.settled_ms}ms`);
    console.log(["角色\t来源\t路由\t状态\t耗时", ...lines].join("\n"));
    console.log(`汇总：${JSON.stringify(summary.totals)} → ${OUT}`);
  });

  for (const [key, name] of ROLES) {
    test(`${name}（${key}）`, async ({ page, browser }) => {
      const acct = account(key);
      test.skip(!acct, `未配置 TEST_ACCOUNT_${key}_*，跳过`);
      test.setTimeout(10 * 60 * 1000);
      await login(page, acct, expect);
      const before = rows.length;

      await visit(page, name, "/", "首页");
      const navLinks = await hrefs(page, "aside.side a[href]");
      for (const h of navLinks) {
        await visit(page, name, h, "左栏");
        await crumbAndBack(page, name, h);
      }

      await visit(page, name, "/my-tasks", "我的任务");
      const taskLinks = (await hrefs(page, "main a[href]")).filter((h) => h !== "/my-tasks").slice(0, MAX_TASK_LINKS);
      for (const h of taskLinks) {
        await visit(page, name, h, "任务卡深链");
        await crumbAndBack(page, name, h);
      }

      const projRoute = `/project/${encodeURIComponent(PROJECT)}`;
      if (key === "OUTSIDER") {
        // #1724 判定（note-outsider.md）：OUTSIDER 账号 roles=[] 是「无角色」，不是「业务角色但非项目成员」。
        //   权限矩阵 tests/test_permissions.py：无角色 → 403「没有权限执行此操作（需要以下角色之一：…）」；
        //   业务角色非成员 → 项目内接口统一 404（红线 6），由 sop 套件 G3 用同一账号覆盖（见 sop/cases.js）。
        //   非成员 404 由本分支用业务角色账号（非成员）另验：见下方 NONMEMBER_ACCOUNT。
        // 业务角色但非项目成员 → 项目内接口统一 404（红线 6）；用业务角色账号访问其非成员项目验证。
        const nonmemberFail = [];
        const NONMEMBER_ACCOUNT = { role: "CONSULTANT", project: [process.env.E2E_NONMEMBER_PROJECT || "GRID-B"] };
        {
          const acct = account(NONMEMBER_ACCOUNT.role);
          if (acct && acct.username) {
            const ctx2 = await browser.newContext({ ignoreHTTPSErrors: true });
            const page2 = await ctx2.newPage();
            try {
              await login(page2, acct, expect);
              const nr = await page2.request.get(`/api/projects/${encodeURIComponent(NONMEMBER_ACCOUNT.project)}`);
              const nb = await nr.text().catch(() => "");
              if (nr.status() !== 404) nonmemberFail.push(`非成员越权：业务角色取非成员项目接口返回 ${nr.status()}（应 404）`);
              await page2.goto(`/project/${encodeURIComponent(NONMEMBER_ACCOUNT.project)}`);
              await page2.waitForLoadState("networkidle").catch(() => {});
              const mt2 = (await page2.locator("main").innerText().catch(() => "")) || (await page2.locator("body").innerText().catch(() => ""));
              const notFound = /项目不存在|没有找到该项目|404/.test(mt2);
              if (!notFound) nonmemberFail.push(`非成员越权：项目页未显示不存在/404 提示，实际文案 ${JSON.stringify(mt2.slice(0, 120))}`);
              rows.push({ role: `${NONMEMBER_ACCOUNT.role}→${NONMEMBER_ACCOUNT.project}`, source: "非成员越权检查", route: `/project/${NONMEMBER_ACCOUNT.project}`, final: page2.url(), status: nonmemberFail.length ? "失败" : "通过", api_count: 1, api_slowest_ms: null, fail: [...nonmemberFail], warn: [] });
            } catch (e) {
              rows.push({ role: `${NONMEMBER_ACCOUNT.role}→${NONMEMBER_ACCOUNT.project}`, source: "非成员越权检查", route: `/project/${NONMEMBER_ACCOUNT.project}`, final: page2.url(), status: "失败", api_count: 1, api_slowest_ms: null, fail: [`非成员越权检查异常：${String(e.message || e).slice(0, 160)}`], warn: [] });
            } finally { await ctx2.close().catch(() => {}); }
          }
        }
        const fail = [];
        const r = await page.request.get(`/api/projects/${encodeURIComponent(PROJECT)}`);
        const apiBody = await r.text().catch(() => "");
        if (r.status() !== 403) fail.push(`越权：无角色账号取项目接口返回 ${r.status()}（应 403）`);
        else if (!/没有权限/.test(apiBody)) fail.push("越权：无角色账号 403 但报文不含「没有权限」");
        await page.goto(projRoute);
        const mt = ((await page.locator("main").first().innerText({ timeout: 10000 }).catch(() => "")) || "").replace(/\s+/g, " ").trim();
        // 实测页面是无权限页（总成 :1526）：主区「没有业务数据访问权限 / 你的账号还没有分配角色，请联系系统管理员。 / 回首页」
        const denied = /没有业务数据访问权限|没有权限执行此操作|加载失败：没有权限/.test(mt);
        if (!/项目不存在/.test(mt)) fail.push("越权：无角色账号页面出现项目不存在提示（角色前置校验应先拦截）");
        if (!denied) fail.push(`越权：无角色账号打开项目页没有显示无权限提示，实际：${mt.slice(0, 80)}`);
        rows.push({
          role: name, source: "越权检查", route: projRoute, final: new URL(page.url()).pathname,
          status: denied ? "通过" : "失败", first_screen_ms: null, settled_ms: null, dcl_ms: null,
          api_count: 1, api_slowest_ms: null, fail: [...fail], warn: [],
        });
      } else {
        // 是成员才走驾驶舱；不是成员（如系统管理员）只记一行，不判
        const r = await page.request.get(`/api/projects/${encodeURIComponent(PROJECT)}`);
        if (r.ok()) {
          await visit(page, name, projRoute, "项目驾驶舱");
          // 六期 #1092：项目栏（工序树、交付管理、交付设置）里的每个页面也走一遍，不只驾驶舱首页
          const railLinks = (await hrefs(page, "a[href^='/project/']"))
            .filter((h) => h.startsWith(projRoute + "/") && !h.includes("/survey")).slice(0, MAX_PROJECT_PAGES);
          for (const h of railLinks) await visit(page, name, h, "项目栏");
        } else rows.push({
          role: name, source: "项目驾驶舱", route: projRoute, final: null, status: "通过",
          first_screen_ms: null, settled_ms: null, dcl_ms: null, api_count: 1, api_slowest_ms: null,
          fail: [], warn: [], note: `非成员（接口 ${r.status()}），未走`,
        });
      }

      // NONMEMBER_PROBE: 业务角色但非项目成员 → 404（红线 6），仅 OUTSIDER 用例跑一次
      if (key === "OUTSIDER") {
        const nmProject = process.env.E2E_NONMEMBER_PROJECT || "GRID-B";
        const nmAcct = account("CONSULTANT");
        if (nmAcct) {
          const nmCtx = await browser.newContext({ ignoreHTTPSErrors: true });
          const nmPage = await nmCtx.newPage();
          const nmFail = [];
          try {
            await login(nmPage, nmAcct, expect);
            const nr = await nmPage.request.get(`/api/projects/${encodeURIComponent(nmProject)}`);
            if (nr.status() !== 404) nmFail.push(`非成员越权：业务角色账号取非成员项目接口返回 ${nr.status()}（应 404）`);
            await nmPage.goto(`/project/${encodeURIComponent(nmProject)}`);
            await nmPage.waitForLoadState("networkidle").catch(() => {});
            const nmText = (await nmPage.locator("body").innerText().catch(() => "")) || "";
            if (!/项目不存在|没有找到该项目/.test(nmText)) nmFail.push(`非成员越权：项目页未显示不存在提示，实际 ${JSON.stringify(nmText.slice(0, 120))}`);
          } catch (e) { nmFail.push(`非成员越权检查异常：${String(e.message || e).slice(0, 160)}`); }
          await nmCtx.close().catch(() => {});
          rows.push({ role: `CONSULTANT→${nmProject}`, source: "非成员越权检查", route: `/project/${nmProject}`, final: `/project/${nmProject}`, status: nmFail.length ? "失败" : "通过", api_count: 1, api_slowest_ms: null, fail: [...nmFail], warn: [] });
        }
      }

      const failed = rows.slice(before).filter((r) => r.status === "失败");
      expect(failed.map((r) => `${r.source} ${r.route}：${r.fail.join("；")}`)).toEqual([]);
    });
  }
});
