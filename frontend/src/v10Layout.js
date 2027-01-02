// 六期 #2564：v10.2 版面自动对比（总成附录 H.3 第 1 条）。e2e/v10-diff.spec.js 用它在演示 v10.2 与平台上抽同一份版面签名再逐项比。
// 本文件不引 @playwright/test：extractSig 传给 page.evaluate 在浏览器里跑，diffSig 纯函数，node --test 可测（v10Layout.test.js）。
//
// 签名字段（两边同一口径）：
//   panels  顶层 .pnl 的标题（第一个 h2/h3/h4），按出现顺序
//   grids   含 ≥2 个面板的栅格容器的列比例（如 "3-2"），按出现顺序；取计算后的列宽，不看类名
//   charts  可见 [data-ch] 的图表类型（heat / donut / line / radar / sankey / hbar ……），按出现顺序
//   tables  可见表格的列头（首行 th，“|”连接），按出现顺序；本身是图表（在 [data-ch] 里，如表格画的热力图）的只计图表
//   hover   各类可点元素悬停后样式是否变化（2.13 第 1 条），spec 里用鼠标实测后填入
//   accordion 同级 details 组：组数、点开一个后是否只开一个（2.13 第 2 条），spec 里实测后填入
//   rail    工序栏连点两个节点后是否只展开一个（2.13 第 2 条；只测平台，演示工序栏不是 details）

// 悬停类别 → 选择器（演示与平台共用工具类 u-btn / u-seg / u-tabs / ri / pnl）
export const HOVER = {
  按钮: ".u-btn:not([disabled]):not(.pri):not(.on)",
  主按钮: ".u-btn.pri:not([disabled])",
  分段: ".u-seg > button:not(.on):not([disabled])",
  页签: '.u-tabs button:not(.on):not([aria-selected="true"]), .v5tabs button:not(.on), [role="tab"][aria-selected="false"]',
  列表行: ".ri",
  可点面板: '.pnl[data-go], .pnl.clk, a.pnl, .pnl[role="button"]',
  可点表格行: 'tr[data-go], tr[data-kc], tr.clk, tr[role="button"], tr[tabindex]',
};

// 在浏览器里跑：root 为签名范围，skip 为不计入的演示注释块（本页改动面板、演示说明）
export function extractSig({ root, skip }) {
  const top = document.querySelector(root) || document.body;
  const vis = (e) => !!(e.offsetWidth || e.offsetHeight || e.getClientRects().length);
  const keep = (e) => vis(e) && !(skip && e.closest(skip));
  const tx = (e) => (e.textContent || "").replace(/\s+/g, " ").trim().slice(0, 60);
  const all = (sel) => [...top.querySelectorAll(sel)].filter(keep);
  const pnls = all(".pnl").filter((p) => !p.parentElement.closest(".pnl"));
  const title = (p) => {
    const h = p.querySelector("h2,h3,h4");
    return h ? tx(h) : "";
  };
  const hasPnl = (e) => e.matches(".pnl") || !!e.querySelector(".pnl");
  const ratio = (ws) => {
    const min = Math.min(...ws);
    for (let k = 1; k <= 6; k += 1) {
      const r = ws.map((w) => (w / min) * k);
      if (r.every((x) => Math.abs(x - Math.round(x)) < 0.12)) return r.map((x) => Math.round(x)).join("-");
    }
    return ws.map((w) => (w / min).toFixed(1)).join("-");
  };
  const grids = [];
  for (const e of all("*")) {
    const cs = getComputedStyle(e);
    if (cs.display !== "grid" && cs.display !== "inline-grid") continue;
    const ws = cs.gridTemplateColumns.split(" ").map(parseFloat).filter((w) => w > 0);
    if (ws.length < 2) continue;
    if ([...e.children].filter((c) => keep(c) && hasPnl(c)).length < 2) continue;
    grids.push(ratio(ws));
  }
  return {
    panels: pnls.map(title).filter(Boolean),
    grids,
    charts: all("[data-ch]").map((e) => e.getAttribute("data-ch")),
    tables: all("table").filter((t) => !t.closest("[data-ch]")).map((t) => {
      const r = t.querySelector("tr");
      return r ? [...r.querySelectorAll("th")].map(tx).join("|") : "";
    }).filter(Boolean),
  };
}

// 标题与列头归一：去掉数字（日期、计数随数据变）、只取“·”“（”前的主名
export function norm(s) {
  return String(s).split(/\s[·|]\s|（|\(/)[0].replace(/\d+(\.\d+)?/g, "#").replace(/\s+/g, " ").trim();
}

const normCols = (h) => h.split("|").map(norm).join("|");

// 有序列表比对：缺的、多的、共有项顺序不同
function listDiff(field, want, got, out) {
  const a = [...want], b = [...got];
  const rest = [...b];
  const common = [];
  for (const x of a) {
    const i = rest.indexOf(x);
    if (i < 0) out.push(`${field}缺少「${x}」`);
    else { rest.splice(i, 1); common.push(x); }
  }
  for (const x of rest) out.push(`${field}多出「${x}」`);
  const order = b.filter((x, i) => common.includes(x) && b.indexOf(x) === i);
  const wantOrder = common.filter((x, i) => common.indexOf(x) === i);
  if (order.join("\u0001") !== wantOrder.join("\u0001")) out.push(`${field}顺序不同：演示 ${wantOrder.join(" → ")}；平台 ${order.join(" → ")}`);
}

// 演示签名 demo 与平台签名 app 比，返回差异清单（中文短句，可直接写进保留平台清单）
export function diffSig(demo, app) {
  const out = [];
  listDiff("面板", demo.panels.map(norm), app.panels.map(norm), out);
  listDiff("栅格", demo.grids, app.grids, out);
  listDiff("图表", demo.charts, app.charts, out);
  listDiff("表格", demo.tables.map(normCols), app.tables.map(normCols), out);
  for (const [k, v] of Object.entries(demo.hover || {})) {
    if (v === true && app.hover?.[k] === false) out.push(`悬停无变化：${k}`);
  }
  const acc = app.accordion;
  if (acc && acc.groups > 0 && !acc.single) out.push("手风琴：同级 details 可同时展开多个");
  if (app.rail && !app.rail.single) out.push("工序栏：可同时展开多个节点");
  // issue 2617：页表 absent 列的旧块（演示里没有、已删掉的）在平台页上又出现即报，不可登记保留
  for (const sel of app.absent || []) out.push(`旧块仍在：${sel}`);
  return out;
}

// 按页判定：keep 为逐条“保留平台”的差异（附录 G、本页改动面板绿标）；enforce 的页有未登记差异或登记了却已不存在的条目即不过
export function judge(diffs, page) {
  const keep = page.keep || [];
  const fresh = diffs.filter((d) => !keep.includes(d));
  const stale = keep.filter((k) => !diffs.includes(k));
  const old = diffs.some((d) => d.startsWith("旧块仍在："));   // issue 2617：旧块出现即失败，未强制的页也拦
  return { fresh, stale, pass: !old && (!page.enforce || (fresh.length === 0 && stale.length === 0)) };
}

// 先覆盖的页（issue 2564）：演示页 id、平台路由、演示身份 → 测试账号（accounts.js 的 TEST_ACCOUNT_<键>_*）。
// enforce：该页已按 v10.2 对齐、差异清零或逐条列入 keep（保留平台）后改 true，CI 即按它拦；未对齐前只出差异清单进 job 摘要。
// rail：另测工序栏同一时刻只展开一个节点（2.13 第 2 条）。
export const PAGES = [
  { id: "kpano", route: "/kb/panorama", role: "ld", acct: "LEAD", enforce: true, keep: [] },
  // issue 2617：absent = 演示里没有、已删掉的旧块（页面根下按选择器找，找到即“旧块仍在”，不可登记保留）。
  // health：旧“健康总览”大卡（筛选 + 大数字 + 趋势条）、能力视角（改在知识全景看）、试写校准单独一行（并进页脚）、三个小环
  { id: "health", route: "/kb/health", role: "ld", acct: "LEAD", enforce: true, keep: [],
    absent: ["section[aria-label='健康总览']", "[aria-label$='能力视角']", "[aria-label='试写校准']", "[aria-label='趋势']",
      "[aria-label='三环'] svg ~ svg"] },
  // gap：流向上方“缺口怎么来的”三句说明、保存视图条、单独的筛选下拉
  { id: "gap", route: "/kb/gaps", role: "ld", acct: "LEAD", enforce: true, keep: [],
    absent: ["[aria-label='缺口怎么来的']", "[aria-label='保存视图']", "select[aria-label='产品']", "select[aria-label='行业']"] },
  // intake（附录 H 漏列，按 v10 c-2-1）：“我投的”不得在左栏（旧版 左 我投的 / 右 现在最缺）
  { id: "intake", route: "/kb/intake", role: "gw", acct: "CONSULTANT", enforce: false, keep: [],
    absent: [".kbin > :first-child [aria-label='投料列表']", ".kbin > :last-child [aria-label='现在最缺']"] },
  // kprod（负责人 01-02 五处冲突结论）：不设“视角”行
  { id: "kprod", route: "/kb/panorama?view=product&product=SOC&page=product", role: "ld", acct: "LEAD", enforce: false, keep: [],
    absent: ["[aria-label='产品视角']"] },
  // kdom（负责人 01-02 五处冲突结论）：环按控制项计数（不取健康总览章节）；页头回知识全景，不出下钻路径、视图筛选一排与右栏
  { id: "kdom", route: "/kb/panorama?domain=MON", role: "ld", acct: "LEAD", enforce: false, keep: [],
    absent: ["[aria-label='本域章节状态']", "nav[aria-label='下钻路径']", ".u-seg[aria-label='视图']", "[aria-label='引用 · 复用']"] },
  // kopsk（负责人 01-02 五处冲突结论：初筛按来源列、位置在来源与采集页签）：入库批次页签不再出初筛小表，批次表按演示六列
  { id: "kopsk", route: "/kb/batches", role: "km", acct: "KB_EXPERT", enforce: false, keep: [],
    absent: ["[aria-label='初筛']", "[aria-label='批次列表'] th:nth-child(7)"] },
  // qevents：根因 | 当前事件（c-1-2）；旧三格分级计数、八步说明句、分级下拉不再出
  { id: "qevents", route: "/quality-incidents", role: "ld", acct: "LEAD", enforce: false, keep: [],
    absent: [".qi-board", ".qi-box", "select[aria-label='按分级过滤']"] },
  { id: "projects", route: "/projects", role: "gw", acct: "CONSULTANT", enforce: true, keep: [] },
  { id: "portfolio", route: "/portfolio", role: "ld", acct: "LEAD", enforce: true, keep: [] },
  { id: "deletions", route: "/deletions", role: "ld", acct: "LEAD", enforce: true, keep: [] },
  { id: "p59-kickoff-pack", route: "/project/BANK-A/n1-mat", role: "gw", acct: "CONSULTANT", rail: true, enforce: true, keep: [] },
];

// 演示里不属于页面本身的说明块：本页改动（v10.2）、平台保留项（v10.1）、演示说明、来源回链
export const DEMO_SKIP = ".v102,.v101,.demo-note,.v5-from";
