// 六期 #2564：v10.2 版面签名（总成附录 H.3、2.13）。演示与平台用同一套抽取函数，再由 diffSig 逐项比。
// 签名字段：panels 面板顺序与标题、grids 栅格列比例、charts 图表类型、tables 表格列头、
//           hover 可点元素悬停时计算样式有无变化、accordion 同级折叠组是否只开一个、groups 工序栏分组与子项。
// 本文件不引 @playwright/test，node --test 可直接加载 diffSig 做单元测试。

// 悬停探测的元素类别（2.13 第 1 条）；演示与平台共用类名（u-btn / u-seg / u-tbl / pnl），平台工序栏用 .rail
export const HOVER_KINDS = {
  btn: ".u-btn:not(.pri):not([disabled])",
  pri: ".u-btn.pri:not([disabled])",
  seg: ".u-seg > button:not(.on):not([aria-pressed=true]):not([aria-checked=true])",
  tab: ".v5tabs button:not(.on), .u-tabs button:not(.on):not([aria-selected=true]), [role=tab][aria-selected=false]",
  chip: ".chips button:not(.on):not([aria-pressed=true])",
  row: "tr[data-go], tr[data-kc], tr.clk, tr[role=link], tr[role=button], tr[tabindex]",
  ri: ".ri, .rail a, .rail button.nd",
  pnl: ".pnl[data-go], .pnl.clk, a.pnl, .pnl[role=link], .pnl[role=button]",
};
export const HOVER_PROBE = 3;   // 每类最多探 3 个，控时

// 图表类型归族：演示 data-ch 与平台形状推断落到同一族再比（H.3 的 热力 / 环 / 双线 / 雷达 / 桑基 / 条形）
const FAMILY = { donut: "ring", rings: "ring", ring: "ring", hbar: "bar", bar: "bar", stack: "bar", line: "line", spark: "line",
  heat: "heat", radar: "radar", sankey: "sankey", flow: "sankey", steps: "steps", gantt: "gantt", swim: "gantt" };
export const chartFamily = (t) => FAMILY[t] || "other";

// —— 页内抽取（page.evaluate 序列化执行，必须自包含）——
// arg：{ root: 作用域选择器, exclude: [不计入的选择器], groups: "demo" | "app" | "" }
export function grabSig(arg) {
  const root = document.querySelector(arg.root);
  if (!root) return { error: `找不到作用域 ${arg.root}` };
  const ex = (e) => (arg.exclude || []).some((s) => e.closest(s));
  const vis = (e) => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length) && getComputedStyle(e).visibility !== "hidden";
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim().slice(0, 40);
  const q = (sel) => [...root.querySelectorAll(sel)].filter((e) => vis(e) && !ex(e));
  const titleOf = (p) => {
    const h = [...p.querySelectorAll("h2,h3,h4,summary")].find((x) => x.closest(".pnl") === p && vis(x));
    if (!h) return "";
    const hh = h.tagName === "SUMMARY" ? h.querySelector("h2,h3,h4") || h : h;
    return norm(hh.textContent);
  };
  // 面板：作用域内最外层 .pnl（嵌套面板归父面板）
  const pnls = q(".pnl").filter((p) => { const up = p.parentElement && p.parentElement.closest(".pnl"); return !up || !root.contains(up); });
  const panels = pnls.map(titleOf).filter(Boolean);
  // 栅格：计算样式为 grid、两列及以上、至少两个直接子元素是或含面板
  const ratio = (cols) => {
    const v = cols.split(/\s+/).map(parseFloat).filter((x) => x > 0);
    if (v.length < 2) return "";
    const m = Math.min(...v), r = v.map((x) => x / m);
    for (let k = 1; k <= 4; k += 1) if (r.every((x) => Math.abs(x * k - Math.round(x * k)) < 0.12)) return r.map((x) => Math.round(x * k)).join(":");
    return r.map((x) => x.toFixed(1)).join(":");
  };
  const grids = [];
  for (const g of q("*")) {
    const cs = getComputedStyle(g);
    if (cs.display !== "grid" && cs.display !== "inline-grid") continue;
    const kids = [...g.children].filter((c) => vis(c) && (c.matches(".pnl") || c.querySelector(".pnl")));
    if (kids.length < 2) continue;
    const r = ratio(cs.gridTemplateColumns);
    if (!r) continue;
    grids.push({ cols: r, panels: kids.map((c) => titleOf(c.matches(".pnl") ? c : c.querySelector(".pnl"))).filter(Boolean) });
  }
  // 图表：data-ch 优先，其次 aria-label 关键词，最后按形状推断
  const KW = [[/甘特|泳道/, "gantt"], [/热力|热图/, "heat"], [/雷达/, "radar"], [/桑基|流向/, "sankey"], [/趋势|折线|双线/, "line"], [/环|占比/, "donut"], [/步骤|两步|五步|四步|步进/, "steps"], [/条形|柱/, "bar"]];
  const shape = (s) => {
    const dash = [...s.querySelectorAll("circle")].filter((c) => c.getAttribute("stroke-dasharray") || c.style.strokeDasharray);
    if (dash.length) return new Set(dash.map((c) => c.getAttribute("r"))).size > 1 ? "rings" : "donut";
    if ([...s.querySelectorAll("polygon")].some((p) => (p.getAttribute("points") || "").trim().split(/[\s,]+/).length >= 10)) return "radar";
    const paths = [...s.querySelectorAll("path")];
    if (paths.filter((p) => /[Cc]/.test(p.getAttribute("d") || "") && getComputedStyle(p).fill !== "none").length >= 2) return "sankey";
    const rects = [...s.querySelectorAll("rect")].filter((r) => parseFloat(r.getAttribute("width")) > 0);
    const lines = s.querySelectorAll("polyline").length + paths.filter((p) => getComputedStyle(p).fill === "none").length;
    if (rects.length >= 9) {
      const xs = new Set(rects.map((r) => r.getAttribute("x"))), ys = new Set(rects.map((r) => r.getAttribute("y")));
      const ws = new Set(rects.map((r) => r.getAttribute("width")));
      if (xs.size >= 3 && ys.size >= 3 && ws.size <= 2) return "heat";
    }
    if (lines && rects.length < 3) return "line";
    if (rects.length) return "bar";
    return "svg";
  };
  const chartOf = (s) => {
    if (s.dataset.ch) return s.dataset.ch;
    const lab = s.getAttribute("aria-label") || "";
    const k = KW.find(([re]) => re.test(lab));
    return k ? k[1] : shape(s);
  };
  const svgs = q("svg").filter((s) => !s.parentElement.closest("svg") && s.getBoundingClientRect().width >= 80 && s.getBoundingClientRect().height >= 40);
  const heatDivs = q(".heat").filter((d) => d.children.length >= 6 && getComputedStyle(d).display.includes("grid"));
  const charts = [...svgs.map(chartOf), ...heatDivs.map(() => "heat")];
  // 表格列头：第一行含 th 的行
  const tables = q("table").map((t) => {
    const tr = [...t.querySelectorAll("tr")].find((r) => r.querySelector("th"));
    return tr ? [...tr.querySelectorAll("th")].map((th) => norm(th.textContent)).join("|") : "";
  }).filter(Boolean);
  // 同级 <details> 组（≥2 个兄弟）
  const seen = new Set(), dgroups = [];
  for (const d of q("details")) {
    const p = d.parentElement;
    if (seen.has(p)) continue;
    seen.add(p);
    const sib = [...p.children].filter((x) => x.tagName === "DETAILS");
    if (sib.length >= 2) dgroups.push({ n: sib.length, open: sib.filter((x) => x.open).length });
  }
  // 工序栏分组：演示 #p59Nav 的 .seg + .seg-items；平台 .rail .tnode
  let groups;
  if (arg.groups === "demo") {
    groups = [...root.querySelectorAll(".seg")].filter((s) => !ex(s) && getComputedStyle(s).display !== "none").map((s) => {
      const c = s.cloneNode(true);
      c.querySelectorAll(".bdg,.chev").forEach((x) => x.remove());
      const box = s.nextElementSibling && s.nextElementSibling.matches(".seg-items") ? s.nextElementSibling : null;
      return { name: norm(c.textContent), items: box ? [...box.querySelectorAll(".ri")].filter((r) => getComputedStyle(r).display !== "none").map((r) => norm((r.querySelector(".lb") || r).textContent)) : [],
        open: !s.classList.contains("closed") };
    });
  } else if (arg.groups === "app") {
    groups = [...root.querySelectorAll(".tnode")].map((n) => ({
      name: norm((n.querySelector(".nd .lbl") || n).textContent),
      items: [...n.querySelectorAll(".kids a")].map((a) => norm((a.querySelector(".lbl") || a).textContent)),
      open: n.querySelector(".nd")?.getAttribute("aria-expanded") === "true",
    }));
  }
  // 悬停候选打标，交给 Playwright 真悬停
  const hover = {};
  let hid = 0;
  for (const [k, sel] of Object.entries(arg.hoverKinds || {})) {
    const all = q(sel);
    hover[k] = { n: all.length, ids: all.slice(0, arg.probe || 3).map((e) => { const id = `h${hid++}`; e.setAttribute("data-lsig", id); return id; }) };
  }
  return { panels, grids, charts, tables, details: dgroups, groups, hover };
}

// 页内读一个元素（可点表格行读第一格）的可见样式
export function styleOf(el) {
  const t = el.tagName === "TR" ? el.querySelector("td,th") || el : el;
  const c = getComputedStyle(t), e = getComputedStyle(el);
  return [c.backgroundColor, e.borderTopColor, c.color, e.boxShadow, e.filter, e.cursor, c.cursor].join("¦");
}

// —— Playwright 侧探测（page 由调用方传入）——
export async function probeHover(page, hover) {
  const out = {};
  for (const [k, { n, ids }] of Object.entries(hover)) {
    let probed = 0, changed = 0;
    for (const id of ids) {
      const loc = page.locator(`[data-lsig="${id}"]`);
      try {
        await page.mouse.move(1, 1);
        await loc.scrollIntoViewIfNeeded({ timeout: 2000 });
        const a = await loc.evaluate(styleOf);
        await loc.hover({ timeout: 2000 });
        await page.waitForTimeout(220);   // 过渡 0.15s；减少动效时本就关闭
        const b = await loc.evaluate(styleOf);
        probed += 1;
        if (a !== b) changed += 1;
      } catch { /* 被遮挡、已卸载：不计 */ }
    }
    out[k] = { n, probed, changed };
  }
  await page.mouse.move(1, 1);
  return out;
}

// 手风琴：同级 details 组点开第一个再点开第二个，第一个应自动收起；工序栏组点开另一节点，已开的应收起
export async function probeAccordion(page, root, groupsKind) {
  return page.evaluate(async ({ root, groupsKind }) => {
    const r = document.querySelector(root);
    if (!r) return { details: [], groups: null };
    const wait = () => new Promise((ok) => setTimeout(ok, 120));
    const res = { details: [], groups: null };
    const seen = new Set();
    for (const d of r.querySelectorAll("details")) {
      const p = d.parentElement;
      if (seen.has(p)) continue;
      seen.add(p);
      const sib = [...p.children].filter((x) => x.tagName === "DETAILS");
      if (sib.length < 2) continue;
      const s0 = sib[0].querySelector("summary"), s1 = sib[1].querySelector("summary");
      if (!s0 || !s1) continue;
      if (!sib[0].open) s0.click();
      await wait();
      if (!sib[1].open) s1.click();
      await wait();
      res.details.push(sib[0].open ? "同时展开" : "只开一个");
    }
    const heads = groupsKind === "demo" ? [...r.querySelectorAll(".seg")] : groupsKind === "app" ? [...r.querySelectorAll(".tnode > .nd")] : [];
    const isOpen = (h) => (groupsKind === "demo" ? !h.classList.contains("closed") : h.getAttribute("aria-expanded") === "true");
    if (heads.length >= 2) {
      const a = heads.find(isOpen) || heads[0], b = heads.find((h) => h !== a && !isOpen(h));
      if (!isOpen(a)) { a.click(); await wait(); }
      if (b) { b.click(); await wait(); res.groups = isOpen(a) && isOpen(b) ? "同时展开" : "只开一个"; }
    }
    return res;
  }, { root, groupsKind });
}

// —— 纯函数：演示签名 vs 平台签名 → 差异清单（中文一行一条）——
const same = (a, b) => a === b || (a && b && (a.includes(b) || b.includes(a)));
const count = (arr) => arr.reduce((m, x) => ((m[x] = (m[x] || 0) + 1), m), {});

// 返回 { diffs, kept }：kept 是平台多出、但列在演示“平台保留项（v10.1）”面板里的（H.3：逐条列为保留平台即算过）
export function diffSig(demo, app) {
  const d = [], kept = [];
  if (app.error) return { diffs: [`平台页抽取失败：${app.error}`], kept };
  const keep = demo.keep || [];
  const isKept = (t) => keep.some((k) => t === k || (k.length >= 4 && t.includes(k)));   // 短词只认全等，免得“依据”放过一切
  // 面板：缺、多、顺序
  const miss = demo.panels.filter((t) => !app.panels.some((x) => same(t, x)));
  const extra = app.panels.filter((t) => !demo.panels.some((x) => same(t, x)));
  miss.forEach((t) => d.push(`面板缺：${t}`));
  extra.forEach((t) => (isKept(t) ? kept : d).push(`面板多：${t}`));
  const order = demo.panels.filter((t) => !miss.includes(t));
  const got = order.map((t) => app.panels.findIndex((x) => same(t, x)));
  for (let i = 1; i < got.length; i += 1) if (got[i] < got[i - 1]) { d.push(`面板顺序：${order[i]} 应在 ${order[i - 1]} 之后`); break; }
  // 栅格：按组内面板标题对位
  for (const g of demo.grids) {
    const m = app.grids.find((x) => g.panels.length && g.panels.every((t) => x.panels.some((y) => same(t, y))));
    const lab = g.panels.join("｜") || "无标题";
    if (!m) d.push(`栅格缺：${g.cols}（${lab}）`);
    else if (m.cols !== g.cols) d.push(`栅格比例：${lab} 应为 ${g.cols}，平台 ${m.cols}`);
  }
  // 图表：按族计数（other 不计）
  const fd = count(demo.charts.map(chartFamily).filter((f) => f !== "other"));
  const fa = count(app.charts.map(chartFamily).filter((f) => f !== "other"));
  for (const f of new Set([...Object.keys(fd), ...Object.keys(fa)])) {
    const a = fa[f] || 0, b = fd[f] || 0;
    if (a < b) d.push(`图表缺：${f} ×${b - a}`);
    if (a > b) d.push(`图表多：${f} ×${a - b}`);
  }
  // 表格列头：名称与顺序
  const left = [...app.tables];
  for (const t of demo.tables) {
    const i = left.indexOf(t);
    if (i >= 0) { left.splice(i, 1); continue; }
    const cols = t.split("|");
    const best = left.map((x, j) => [j, x.split("|").filter((c) => cols.includes(c)).length]).sort((a, b) => b[1] - a[1])[0];
    if (best && best[1] >= Math.ceil(cols.length / 2)) { d.push(`表格列：应为 ${t}，平台 ${left[best[0]]}`); left.splice(best[0], 1); } else d.push(`表格缺：${t}`);
  }
  left.forEach((t) => (isKept(t) || t.split("|").some(isKept) ? kept : d).push(`表格多：${t}`));
  // 悬停（2.13 第 1 条）：平台上探到的可点元素都应有样式变化
  for (const [k, h] of Object.entries(app.hover || {})) if (h.probed && h.changed < h.probed) d.push(`悬停无变化：${k} ${h.probed - h.changed}/${h.probed}`);
  // 手风琴（2.13 第 2 条）：同级只开一个、默认只开一张
  (app.accordion?.details || []).forEach((r, i) => r !== "只开一个" && d.push(`手风琴：第 ${i + 1} 组 details ${r}`));
  (app.details || []).forEach((g, i) => g.open > 1 && d.push(`手风琴：第 ${i + 1} 组默认展开 ${g.open} 张`));
  if (app.accordion?.groups && app.accordion.groups !== "只开一个") d.push(`手风琴：工序栏节点${app.accordion.groups}`);
  // 工序栏分组与子项
  if (demo.groups && app.groups) {
    const dn = demo.groups.map((g) => g.name).join("|"), an = app.groups.map((g) => g.name).join("|");
    if (dn !== an) d.push(`工序栏分组：应为 ${dn}，平台 ${an}`);
    for (const g of demo.groups) {
      const m = app.groups.find((x) => x.name === g.name);
      if (m && m.items.join("|") !== g.items.join("|")) d.push(`工序栏 ${g.name} 子项：应为 ${g.items.join("|")}，平台 ${m.items.join("|")}`);
    }
  }
  return { diffs: d, kept };
}
