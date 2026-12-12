// 六期 #1092 走查工具（#1109）：按角色登录，遍历左栏、我的任务卡深链、面包屑与返回，逐页记录错误与耗时。
// 账号只取环境变量，不写死口令；某角色没配账号就 skip（CI 的 compose 冒烟不配这些变量，整份 skip）。
//   TEST_ACCOUNT_<角色>_USERNAME / _PASSWORD / _TOTP_SECRET（Base32，本机现算动态码）或 _TOTP（现成动态码）
//   角色：CONSULTANT 顾问、PM 项目经理、KB_EXPERT 知识专家、BIZ_OWNER 业务负责人、SYSADMIN 系统管理员、LEAD 负责人、OUTSIDER 非项目成员
// 其他：E2E_BASE_URL（playwright.config.js）、E2E_PROJECT（默认虚拟项目 BANK-A）、E2E_MAX_TASK_LINKS（默认 15）、E2E_MAX_PROJECT_PAGES（项目栏页面数上限，默认 40）
// 阈值沿用 M5 压测（loadtest/locustfile.py）：普通接口 API_P95_MS=1000、知识检索 SEARCH_P95_MS=2000、对话 CHAT_P95_MS=5000；
//   页面首屏与主要操作 E2E_PAGE_MS（默认 3000）。超阈值只标黄（warn）不失败；死链、越权、错误态/空白页、5xx、未捕获异常判失败。
// 结果：frontend/e2e/out/role-walk.json（已 gitignore），控制台打印 角色 × 路由 × 状态 × 耗时 汇总表。
import { createHmac } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, test } from "@playwright/test";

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

// RFC 6238 TOTP（30 秒、6 位、SHA-1），只用 Node 标准库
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

function account(key) {
  const p = `TEST_ACCOUNT_${key}_`;
  const user = env[`${p}USERNAME`], pass = env[`${p}PASSWORD`];
  const code = env[`${p}TOTP`] || (env[`${p}TOTP_SECRET`] ? totp(env[`${p}TOTP_SECRET`]) : "");
  return user && pass && code ? { user, pass, code } : null;
}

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
  const link = links.last();
  const href = await link.getAttribute("href");
  const from = new URL(page.url()).pathname;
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

async function login(page, acct) {
  await page.goto("/login");
  await page.getByLabel("用户名").fill(acct.user);
  await page.getByLabel("口令").fill(acct.pass);
  await page.getByLabel(/动态码/).fill(acct.code);
  await page.getByRole("button", { name: "登录" }).click();
  await expect(page).not.toHaveURL(/\/login/);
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
    test(`${name}（${key}）`, async ({ page }) => {
      const acct = account(key);
      test.skip(!acct, `未配置 TEST_ACCOUNT_${key}_*，跳过`);
      test.setTimeout(10 * 60 * 1000);
      await login(page, acct);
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
        // 红线 6：非项目成员看不到项目，接口 404，页面显示“项目不存在或你不是成员”
        const r = await page.request.get(`/api/projects/${encodeURIComponent(PROJECT)}`);
        await page.goto(projRoute);
        const shown = await page.getByLabel("项目不存在").isVisible({ timeout: 10000 }).catch(() => false);
        const fail = [];
        if (r.status() !== 404) fail.push(`越权：非项目成员取项目接口返回 ${r.status()}（应 404）`);
        if (!shown) fail.push("越权：非项目成员打开项目页没有显示“项目不存在”");
        rows.push({
          role: name, source: "越权检查", route: projRoute, final: new URL(page.url()).pathname,
          status: fail.length ? "失败" : "通过", first_screen_ms: null, settled_ms: null, dcl_ms: null,
          api_count: 1, api_slowest_ms: null, fail, warn: [],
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

      const failed = rows.slice(before).filter((r) => r.status === "失败");
      expect(failed.map((r) => `${r.source} ${r.route}：${r.fail.join("；")}`)).toEqual([]);
    });
  }
});
