// 六期 #2564：从演示 v10.2 逐页抽版面签名，写 e2e/v102-layout.json（进仓库，平台侧 v102-layout.spec.js 拿它比）。
// 演示改版后重跑：cd frontend && node e2e/v102-extract.mjs   （用本机 Google Chrome，不下载浏览器）
import { createHash } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { chromium } from "@playwright/test";
import { HOVER_KINDS, HOVER_PROBE, grabSig, probeAccordion, probeHover } from "./layoutSig.js";

const HERE = dirname(fileURLToPath(import.meta.url));
const CFG = JSON.parse(readFileSync(join(HERE, "v102-layout.pages.json"), "utf8"));
const FILE = join(HERE, "..", "..", CFG.demo);
const html = readFileSync(FILE);

const browser = await chromium.launch({ channel: process.env.E2E_CHANNEL || "chrome" });
const ctx = await browser.newContext({ viewport: CFG.viewport, reducedMotion: "reduce" });
const page = await ctx.newPage();
const errs = [];
page.on("pageerror", (e) => errs.push(String(e)));
const out = { demo: CFG.demo, sha256: createHash("sha256").update(html).digest("hex"), viewport: CFG.viewport, pages: {} };

for (const [key, p] of Object.entries(CFG.pages)) {
  await page.goto(pathToFileURL(FILE).href, { waitUntil: "load" });
  await page.evaluate((r) => document.querySelector(`#v5Role button[data-role="${r}"]`)?.click(), p.role);
  await page.evaluate((id) => window.v5Go(id), p.demo);
  await page.waitForTimeout(400);
  const sc = CFG.scopes[p.scope || "page"];
  const sig = await page.evaluate(grabSig, { root: sc.demo, exclude: sc.exclude, groups: sc.groups ? "demo" : "", hoverKinds: HOVER_KINDS, probe: HOVER_PROBE });
  // 演示每页末尾“平台保留项（v10.1）”：平台多出这些不算差异（负责人 12-23 同意保留，总成附录 G）
  sig.keep = await page.evaluate(() => [...document.querySelectorAll(".page.on .v101 tr")].flatMap((tr) => {
    const td = tr.querySelectorAll("td");
    if (td.length < 3) return [];
    const els = [...td[2].querySelectorAll("a,.u-chip")].map((x) => x.textContent.replace(/\s*→\s*$/, "").trim());
    return [td[1].textContent.replace(/（[^）]*）$/, "").trim(), ...els].filter(Boolean);
  }));
  sig.hover = await probeHover(page, sig.hover);
  sig.accordion = await probeAccordion(page, sc.demo, sc.groups ? "demo" : "");
  const on = await page.evaluate(() => document.querySelector(".page.on")?.dataset.page);
  if (on !== p.demo) sig.error = `切页后当前页是 ${on}，不是 ${p.demo}`;
  out.pages[key] = sig;
  console.log(`${key}\t面板 ${sig.panels.length}\t栅格 ${sig.grids.map((g) => g.cols).join(",")}\t图表 ${sig.charts.join(",")}\t表格 ${sig.tables.length}${sig.error ? "\t" + sig.error : ""}`);
}
await browser.close();
if (errs.length) console.log("演示页脚本报错：", errs.slice(0, 3).join(" / "));
writeFileSync(join(HERE, "v102-layout.json"), JSON.stringify(out, null, 1) + "\n");
console.log("已写 e2e/v102-layout.json");
