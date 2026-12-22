/* global process, window, document, getComputedStyle, console */
// 从 60-v10 演示按“身份 × 页面 × 页签”真渲染后抽元素清单（六期 v10 对齐第 1 步，决策 12-22）。
// 用法：node frontend/scripts/v10-inventory.cjs <演示html> <输出json>
const { chromium } = require("@playwright/test");
const path = require("path");
const fs = require("fs");

(async () => {
  const [demo, out] = process.argv.slice(2);
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1600, height: 1000 } });
  page.on("dialog", (d) => d.dismiss());
  await page.goto(require("url").pathToFileURL(path.resolve(demo)).href);
  await page.waitForFunction(() => typeof window.v5Go === "function");
  const roles = await page.$$eval("#v5Role button", (bs) => bs.map((b) => b.dataset.role));
  const pages = await page.$$eval("section.page[data-page]", (ss) => ss.map((s) => s.dataset.page));
  const inv = {};
  for (const role of roles) {
    await page.click(`#v5Role button[data-role="${role}"]`);
    for (const id of pages) {
      await page.evaluate((i) => window.v5Go(i), id);
      await page.waitForTimeout(60);
      const tabs = await page.evaluate((i) => {
        const s = document.querySelector(`section.page[data-page="${i}"]`);
        const bar = s && s.querySelector(".v5tabs[data-v5tabs]");
        return bar ? [...bar.querySelectorAll("button")].filter((b) => b.offsetParent).map((b) => b.dataset.tab || b.textContent.trim()) : [null];
      }, id);
      for (const tab of tabs) {
        if (tab) {
          await page.evaluate(([i, t]) => {
            const s = document.querySelector(`section.page[data-page="${i}"]`);
            const b = [...s.querySelectorAll(".v5tabs[data-v5tabs] button")].find((x) => (x.dataset.tab || x.textContent.trim()) === t);
            b && b.click();
          }, [id, tab]);
          await page.waitForTimeout(40);
        }
        const r = await page.evaluate((i) => {
          const s = document.querySelector(`section.page[data-page="${i}"]`);
          if (!s || !s.offsetParent && getComputedStyle(s).display === "none") return null;
          const vis = (e) => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
          const tx = (e) => (e.textContent || "").replace(/\s+/g, " ").trim().slice(0, 60);
          const q = (sel) => [...s.querySelectorAll(sel)].filter(vis);
          const act = (e) => {
            const t = e.dataset.go ? "→" + e.dataset.go + (e.dataset.gtab ? "#" + e.dataset.gtab : "")
              : e.getAttribute("onclick") ? "fn:" + e.getAttribute("onclick").split("(")[0]
              : e.dataset.toast ? "提示" : e.dataset.v5 ? "v5:" + e.dataset.v5 : "";
            return tx(e) + (t ? " ⟶ " + t : "");
          };
          const uniq = (a) => [...new Set(a.filter(Boolean))];
          return {
            h1: uniq(q("h1").map(tx)),
            panels: uniq(q("h3,h4").map(tx)),
            segs: uniq(q(".u-seg").map((g) => [...g.querySelectorAll("button")].filter(vis).map(tx).join("|"))),
            buttons: uniq(q("button,.u-btn,a[data-go],a.lnk,[data-go]:not(button),[onclick]:not(button)").filter((e) => !e.closest(".u-seg") && !e.closest(".v5tabs")).map(act)),
            charts: q("svg.ch,canvas,svg[id]").length,
            tables: q("table").map((t) => [...t.querySelectorAll("th")].map(tx).join("|")).filter(Boolean),
          };
        }, id);
        if (!r) continue;
        const k = id + (tab ? " · " + tab : "");
        (inv[k] = inv[k] || { roles: [], ...r }).roles.push(role);
        for (const f of ["buttons", "panels"]) inv[k][f] = [...new Set([...inv[k][f], ...r[f]])];
      }
    }
  }
  fs.writeFileSync(out, JSON.stringify({ roles, pages, inv }, null, 1));
  console.log("roles", roles.length, "pages", pages.length, "entries", Object.keys(inv).length);
  await browser.close();
})();
