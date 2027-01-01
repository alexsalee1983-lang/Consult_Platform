// #2564 v10.2 版面自动对比：在浏览器页上实测签名（extractSig + 悬停 + 手风琴 + 工序栏）。v10-diff.spec.js 用，不引 @playwright/test。
import { HOVER, extractSig } from "../src/v10Layout.js";

// 各类可点元素：取范围内第一个可见的，鼠标移开 → 移上，比计算样式（底色、文字、边框、阴影、滤镜；表格行比首格底色）
export async function hoverSig(page, root, skip) {
  const out = {};
  for (const [k, sel] of Object.entries(HOVER)) {
    const found = await page.evaluate(({ root, sel, skip }) => {
      document.querySelectorAll("[data-hv]").forEach((x) => x.removeAttribute("data-hv"));
      const top = document.querySelector(root) || document.body;
      const e = [...top.querySelectorAll(sel)].find((x) => (x.offsetWidth || x.offsetHeight) && !(skip && x.closest(skip)));
      if (e) e.setAttribute("data-hv", "1");
      return !!e;
    }, { root, sel, skip });
    if (!found) continue;
    const el = page.locator("[data-hv]").first();
    const style = () => el.evaluate((e) => {
      const c = getComputedStyle(e), td = e.tagName === "TR" && e.querySelector("td");
      return [c.backgroundColor, c.color, c.borderColor, c.boxShadow, c.filter, td ? getComputedStyle(td).backgroundColor : ""].join(";");
    });
    await el.scrollIntoViewIfNeeded({ timeout: 3000 }).catch(() => {});
    await page.mouse.move(1, 1);
    await page.waitForTimeout(250);
    const before = await style().catch(() => "");
    const box = await el.boundingBox().catch(() => null);
    if (!box) continue;
    await page.mouse.move(box.x + Math.min(8, box.width / 2), box.y + box.height / 2);
    await page.waitForTimeout(250);
    out[k] = before !== (await style().catch(() => before));
  }
  await page.mouse.move(1, 1);
  return out;
}

// 同级 details 组（同一父元素下 ≥2 个）：每组连点两个收起的 summary，之后开着的 ≤1 才算手风琴
export async function accordionSig(page, root, skip) {
  const n = await page.evaluate(({ root, skip }) => {
    const top = document.querySelector(root) || document.body;
    const groups = new Set();
    for (const d of top.querySelectorAll("details")) {
      if (!(d.offsetWidth || d.offsetHeight) || (skip && d.closest(skip))) continue;
      if ([...d.parentElement.children].filter((c) => c.tagName === "DETAILS").length >= 2) groups.add(d.parentElement);
    }
    [...groups].forEach((g, i) => g.setAttribute("data-acc", String(i)));
    return groups.size;
  }, { root, skip });
  let single = true;
  for (let i = 0; i < Math.min(n, 3); i += 1) {
    const kids = page.locator(`[data-acc="${i}"] > details`);
    const c = await kids.count();
    for (let j = 0, clicked = 0; j < c && clicked < 2; j += 1) {
      if (await kids.nth(j).evaluate((e) => e.open)) continue;
      await kids.nth(j).locator(":scope > summary").click({ position: { x: 6, y: 6 }, timeout: 3000 }).catch(() => {});
      clicked += 1;
    }
    if ((await kids.evaluateAll((es) => es.filter((e) => e.open).length)) > 1) single = false;
  }
  return { groups: n, single };
}

// 平台工序栏：点两个不同的节点，展开的节点 ≤1
export async function railSig(page) {
  const nd = page.locator("nav.rail .tree .nd");
  if ((await nd.count()) < 3) return null;
  for (const j of [1, 2]) await nd.nth(j).click({ timeout: 3000 }).catch(() => {});
  const open = await page.locator('nav.rail .tree .nd[aria-expanded="true"]').count();
  return { single: open <= 1 };
}

export async function sigOf(page, root, skip) {
  const s = await page.evaluate(extractSig, { root, skip });
  s.hover = await hoverSig(page, root, skip);
  s.accordion = await accordionSig(page, root, skip);
  return s;
}
