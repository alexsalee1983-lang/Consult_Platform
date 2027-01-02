// 六期 #2566（2/3）健康总览按 v10.2（总成 v3.7 6.2、附录 H.1 第二行）：AC-v102-health-01～05。
// 接口字段按 H.2 与 PR #2572：overview.grid_layers / grid（12 域 × 4 层）/ focus {rows, counts}；接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
const who = { roles: ["knowledge_admin"] };
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: who.roles } }),
}));

const { default: KbHealth } = await import("./KbHealth.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el, loc;
function Loc() { loc = useLocation(); return null; }
async function render(path = "/kb/health") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><KbHealth /><Loc /></MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; who.roles = ["knowledge_admin"]; });

const DOMS = [["GOV", "治理与战略"], ["ORG", "组织与人员"], ["POL", "制度与流程"], ["CLS", "数据分类分级"], ["PRC", "数据处理活动"],
  ["XB", "数据出境"], ["PI", "个人信息保护"], ["SUP", "供应链与外包"], ["MON", "安全监测与运营"], ["TEC", "技术防护"],
  ["CRY", "密码应用"], ["AI", "量子与 AI 安全"]].map(([key, name]) => ({ key, name }));
const LAY = ["依据", "方法", "实践", "样例"];
const OVERVIEW = { rules_version: "r7", updated_at: "2027-01-01 06:00",
  filters: { industries: ["银行"], regions: ["中国大陆"], products: ["DSG", "SOC"], default: { product: "DSG", industry: "银行", region: "中国大陆" } },
  applied: { industry: "银行", region: "中国大陆", product: "全部" },
  combo: { product: "DSG", industry: "银行", region: "中国大陆", is_default: true },
  writable_rate: 71, defined_rate: 88, basis_rate: 96, basis_target: 95, banners: [],
  trend: { points: [{ date: "2026-12-10", rate: 63, defined_rate: 82 }, { date: "2026-12-20", rate: 66, defined_rate: 85 }, { date: "2027-01-01", rate: 71, defined_rate: 88 }], target: 70, fill_month: 14 },
  domains: DOMS,
  cells: [{ product: "DSG", rate: 71, domains: { GOV: { writable: 2 }, MON: { weak: 1, reasons: { missing: 1 } } },
    domain_rates: { GOV: 85, MON: 72 }, domain_rates_base: { GOV: 80, MON: 70 } },
  { product: "SOC", rate: 52, domains: { GOV: { writable: 1 } }, domain_rates: { GOV: 60 } }],
  grid_layers: LAY,
  grid: DOMS.map((x) => ({ domain: x.key, layers: Object.fromEntries(LAY.map((l) => [l, x.key === "MON" && l === "实践"
    ? { status: "weak", reasons: { none: 1 } } : x.key === "CRY" && l === "样例" ? { status: "blocked", reasons: { notfound: 2 } }
      : x.key === "AI" && l !== "依据" ? { status: "grey" } : { status: "writable" }])) })),
  focus: { counts: { person: 5, agent: 24, feed: 15 }, rows: [
    { gap_id: 9, cell: "DSG:MON", layer: "实践", state: "勉强", status: "open", chapters: 4, projects: 2, impact: 8, overdue: false, blocking: true, who: "专家甲", need_by: "2027-01-15", wait_key: "person", wait: "卡在人身上", fix: "补经验" },
    { gap_id: 24, cell: "DSG:CRY", layer: "样例", state: "不能写", status: "open", chapters: 3, projects: 1, impact: 3, overdue: true, blocking: false, who: "知识管理员", need_by: "2026-12-30", wait_key: "feed", wait: "等投料", fix: "投料" },
  ] },
};
const baseStub = () => Object.assign(stub, { myTasks: () => Promise.resolve({ tasks: [] }), kbHealthOverview: () => Promise.resolve(OVERVIEW),
  kbTrialCalibration: () => Promise.resolve({ last: null, pending: 0 }), kbGapBoard: () => Promise.resolve({ rows: [], flow: {} }) });
const h3 = (c) => [...c.querySelectorAll("h3")].map((x) => x.textContent.trim());

test("AC-v102-11 AC-v102-health-01 版面：环 | 趋势（c-1-2）→ 热力 | 雷达 → 先补这几格 → 按产品 × 域看（折叠）→ 逐产品一行；三个写死待办按钮删去", async () => {
  baseStub();
  const c = await render();
  const order = h3(c).filter((t) => ["30 天趋势", "四态 · 域 × 层", "各域可写率", "先补这几格", "按产品 × 域看", "逐产品可写率"].includes(t));
  expect(order).toEqual(["30 天趋势", "四态 · 域 × 层", "各域可写率", "先补这几格", "按产品 × 域看", "逐产品可写率"]);
  expect(c.querySelector(".ch-pair.c-1-2 [aria-label='三环']")).toBeTruthy();
  expect(c.querySelector(".ch-pair.c-1-2 [aria-label='30 天走势']")).toBeTruthy();
  const row2 = c.querySelector("[aria-label='热力图']").parentElement;
  expect(row2.classList.contains("ch-pair")).toBe(true);
  expect(row2.querySelector("[aria-label='各域可写率']")).toBeTruthy();
  expect(c.querySelector("[aria-label='本页待办动作']")).toBeNull();
  expect([...c.querySelectorAll("a")].map((a) => a.textContent)).not.toContain("拍板");
  const det = [...c.querySelectorAll("details")].find((d) => d.querySelector("summary h3")?.textContent === "按产品 × 域看");
  expect(det && det.open).toBe(false);
  expect(det.querySelector("[aria-label='知识健康热力图']")).toBeTruthy();
});

test("AC-v102-health-02 主热图按所选组合 12 域 × 4 层四态；图例写“依据层可用率 门槛 95%”", async () => {
  baseStub();
  const c = await render();
  const t = c.querySelector("table[aria-label='域 × 层热力图']");
  expect([...t.querySelectorAll("thead th")].map((x) => x.textContent).slice(1)).toEqual(LAY);
  expect(t.querySelectorAll("tbody tr").length).toBe(12);
  expect(t.querySelector("tbody tr th").textContent).toContain("治理与战略");
  expect(t.querySelector("[aria-label='安全监测与运营 · 实践 勉强']").textContent).toContain("没有");
  expect(t.querySelector("[aria-label='密码应用 · 样例 不能写']").textContent).toContain("找不到");
  expect(t.querySelectorAll(".hc-n").length).toBe(3);
  expect(c.querySelector("[aria-label='三环']").textContent).toContain("依据层可用 96%（门槛 95%）");   // v10.2 图例原文
});

test("AC-v102-08 AC-v102-10 AC-v102-health-03 先补这几格：列 格 · 状态 · 影响 · 卡在 · 动作，计数一行，点去处理跳缺口列表高亮那一条", async () => {
  baseStub();
  const c = await render();
  const sec = c.querySelector("[aria-label='先补这几格']");
  expect([...sec.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["格", "状态", "影响", "卡在", ""]);
  expect(sec.textContent).toContain("等人做 5 · 平台在补 24 · 等投料 15");
  const rows = sec.querySelectorAll("tbody tr");
  expect(rows.length).toBe(2);
  expect(rows[0].textContent).toContain("安全监测与运营 · 实践");
  expect(rows[0].textContent).toContain("阻塞交付 · 解锁 4 章 · 2 个项目要用");
  expect(rows[0].textContent).toContain("专家甲补经验 · 01-15");
  expect(rows[1].textContent).toContain("逾期");
  expect(rows[1].textContent).toContain("等投料（任何人）");
  expect(rows[0].querySelector("a").getAttribute("href")).toBe("/kb/gaps?hl=9");
});

test("AC-v102-07 AC-v102-health-04 顾问点格只看状态：先补这几格没有去处理按钮", async () => {
  who.roles = ["consultant"];
  baseStub();
  const c = await render();
  const sec = c.querySelector("[aria-label='先补这几格']");
  expect(sec.querySelectorAll("tbody tr").length).toBe(2);
  expect(sec.querySelector("a")).toBeNull();
});

test("AC-v102-health-05 趋势为带日期轴双线图；雷达加 30 天前虚线与原因四类计数", async () => {
  baseStub();
  const c = await render();
  const tr = c.querySelector("[aria-label='30 天走势']");
  const svg = tr.querySelector("svg");
  expect(svg.querySelectorAll("polyline").length).toBe(2);
  expect(tr.textContent).toContain("12-10");
  expect(tr.textContent).toContain("01-01");
  const rd = c.querySelector("[aria-label='各域可写率']");
  expect(rd.querySelector("polygon[stroke-dasharray][data-base]")).toBeTruthy();
  expect(rd.textContent).toContain("虚线为 30 天前");
  expect(rd.textContent).toContain("没有 1 · 过时 0 · 不可信 0 · 找不到 2");
});

// issue 2584：版面门禁比的是版面不是数据——库里没趋势点、没格子、没 focus 时图表槽位与表头照样在（同演示签名）
test("数据不足时版面不变：趋势与热图留 data-ch 槽位，先补这几格留表头；能力视角不出（v10.2 无此块）", async () => {
  baseStub();
  stub.kbHealthOverview = () => Promise.resolve({ ...OVERVIEW, trend: { points: [], target: 70 }, grid: [], focus: undefined,
    views: [{ product: "SOC", view_kind: "能力", nodes: [{ key: "n1", name: "运营定位", counts: {} }] }] });
  const c = await render();
  expect(c.querySelector("[aria-label='30 天走势'] [data-ch='line']")).not.toBeNull();
  expect(c.querySelector("[aria-label='热力图'] [data-ch='heat']")).not.toBeNull();
  const heads = [...c.querySelectorAll("[aria-label='先补这几格'] th")].map((x) => x.textContent.trim());
  expect(heads).toEqual(["格", "状态", "影响", "卡在", ""]);
  expect(c.querySelector("[aria-label='SOC 能力视角']")).toBeNull();
});

// issue 2584：有 focus 但没有行（后端已出字段、CI 库里没有要人做的格）时表头照样在，空态写在表里
test("先补这几格没有行时照样留表头，空态在表里", async () => {
  baseStub();
  stub.kbHealthOverview = () => Promise.resolve({ ...OVERVIEW, focus: { counts: { person: 0, agent: 3, feed: 0 }, rows: [] } });
  const c = await render();
  const heads = [...c.querySelectorAll("[aria-label='先补这几格'] th")].map((x) => x.textContent.trim());
  expect(heads).toEqual(["格", "状态", "影响", "卡在", ""]);
  expect(c.querySelector("[aria-label='先补这几格'] tbody").textContent).toContain("没有要人做或等投料的格");
});

const flush = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const pick = async (c, label, v) => {
  const s = c.querySelector(`select[aria-label='${label}']`);
  await act(async () => { s.value = v; s.dispatchEvent(new Event("change", { bubbles: true })); });
  await flush();
};

// #2590：AC-v102-06 健康总览组合与页签写进地址并重取，热图 12 域 × 4 层随组合变（总成 F.10、6.10 组合与页签行）
test("AC-v102-06 改产品 × 行业 × 地域写进地址并重取、热图随组合变；切月度计划页签写进地址且组合不丢；带地址打开可还原", async () => {
  baseStub();
  const qs = [];
  stub.kbHealthOverview = (q) => { qs.push(q); const soc = q.product === "SOC";
    return Promise.resolve({ ...OVERVIEW, filters: { ...OVERVIEW.filters, industries: ["银行", "电力"], regions: ["中国大陆", "香港"] },
      combo: { product: q.product || "DSG", industry: q.industry || "银行", region: q.region || "中国大陆", is_default: !q.product },
      grid: OVERVIEW.grid.map((g) => ({ ...g, layers: Object.fromEntries(LAY.map((l) => [l, { status: soc ? "blocked" : "writable", reasons: soc ? { notfound: 1 } : {} }])) })) }); };
  const c = await render();
  // issue 2617（v10.2 页头）：筛选并进页头组合芯片，点芯片展开三个下拉
  expect(c.querySelector("[aria-label='组合'] .u-chip").textContent).toBe("DSG × 银行 × 中国大陆");
  await act(async () => { c.querySelector("[aria-label='组合'] .u-chip").click(); });
  const heat = () => c.querySelector("table[aria-label='域 × 层热力图']");
  expect(heat().querySelectorAll("tbody tr").length).toBe(12);
  expect(heat().querySelector("[aria-label='治理与战略 · 依据 可写']")).toBeTruthy();
  await pick(c, "产品", "SOC");
  await pick(c, "行业", "电力");
  await pick(c, "地域", "香港");
  expect(qs.at(-1)).toEqual({ product: "SOC", industry: "电力", region: "香港" });
  const p = new URLSearchParams(loc.search);
  expect([p.get("product"), p.get("industry"), p.get("region")]).toEqual(["SOC", "电力", "香港"]);
  expect(heat().querySelectorAll("tbody tr").length).toBe(12);
  expect(heat().querySelector("[aria-label='治理与战略 · 依据 不能写']")).toBeTruthy();
  expect(c.textContent).toContain("SOC × 电力 × 香港");
  const tab = [...c.querySelectorAll("[role='tab']")].find((b) => b.textContent === "月度计划");
  await act(async () => { tab.click(); });
  const p2 = new URLSearchParams(loc.search);
  expect(p2.get("tab")).toBe("plan");
  expect([p2.get("product"), p2.get("industry"), p2.get("region")]).toEqual(["SOC", "电力", "香港"]);
  expect(tab.getAttribute("aria-selected")).toBe("true");
  act(() => root.unmount()); el.remove(); qs.length = 0;
  const c2 = await render("/kb/health?product=SOC&industry=电力&region=香港");
  expect(qs[0]).toEqual({ product: "SOC", industry: "电力", region: "香港" });
  await act(async () => { c2.querySelector("[aria-label='组合'] .u-chip").click(); });
  expect(c2.querySelector("select[aria-label='产品']").value).toBe("SOC");
  expect(c2.querySelector("select[aria-label='行业']").value).toBe("电力");
  act(() => root.unmount()); el.remove();
  const c3 = await render("/kb/health?tab=plan&product=SOC");
  expect([...c3.querySelectorAll("[role='tab']")].find((b) => b.getAttribute("aria-selected") === "true").textContent).toBe("月度计划");
});

// #2590：AC-v102-12 依据层可用率低于门槛 95% 出页顶红色横幅；知识管理员“去处理”到知识运营来源与采集，知识专家不出（总成 F.10、6.10 红色横幅行）
const BASIS_LOW = { basis_rate: 93, banners: [{ key: "basis_rate", kind: "basis_rate", text: "依据层可用率 93% 低于 95%" }] };
test("AC-v102-12 依据层可用率 93% 低于门槛：页顶红色横幅，知识管理员点“去处理”到知识运营来源与采集", async () => {
  baseStub();
  stub.kbHealthOverview = () => Promise.resolve({ ...OVERVIEW, ...BASIS_LOW });
  const c = await render();
  const b = c.querySelector("[role='alert']");
  expect(b).toBeTruthy();
  expect(b.classList.contains("alert-r")).toBe(true);
  expect(b.compareDocumentPosition(c.querySelector("[aria-label='三环']")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(b.textContent).toContain("依据层可用率 93% 低于 95%");
  const a = [...b.querySelectorAll("a")].find((x) => x.textContent.includes("去处理"));
  expect(a.getAttribute("href")).toBe("/kb/sources");
  expect(c.querySelector("[aria-label='三环'] .lt-r").textContent).toBe("依据层可用 93%（门槛 95%）");
});

test("AC-v102-12 知识专家同看：有横幅但不出“去处理”（知识运营只给知识管理员）", async () => {
  who.roles = ["knowledge_expert"];
  baseStub();
  stub.kbHealthOverview = () => Promise.resolve({ ...OVERVIEW, ...BASIS_LOW });
  const c = await render();
  const b = c.querySelector("[role='alert']");
  expect(b.textContent).toContain("依据层可用率 93%");
  expect(b.querySelector("a")).toBeNull();
});

test("AC-v102-12 可用率 ≥95% 且无红线异常：不出横幅", async () => {
  baseStub();
  const c = await render();
  expect(c.querySelector("[role='alert']")).toBeNull();
});

// issue 2617（负责人 01-02“还是老页面”）：页头 能不能写 + 组合芯片；状态条；旧大卡、能力视角、试写校准行、三个小环都不出
test("v10.2 页头与旧块：能不能写、组合芯片、状态条；无旧大卡 / 能力视角 / 试写校准行 / 三个小环", async () => {
  baseStub();
  stub.kbHealthOverview = () => Promise.resolve({ ...OVERVIEW, month_progress: 64,
    views: [{ product: "SOC", view_kind: "能力", nodes: [{ key: "n1", name: "运营定位", counts: {} }] }] });
  const c = await render();
  expect(c.querySelector(".cap").textContent).toBe("知识中心 · 能不能写");
  expect(c.querySelector("[aria-label='组合'] .u-chip").textContent).toBe("DSG × 银行 × 中国大陆");
  expect(c.querySelector("[aria-label='状态条']").textContent).toContain("规则集 r7 · 快照 2027-01-01 06:00 · 未补缺口 44");
  expect(c.querySelector("section[aria-label='健康总览']")).toBeNull();
  expect(c.querySelector("[aria-label$='能力视角']")).toBeNull();
  expect(c.querySelector("[aria-label='试写校准']")).toBeNull();
  const rings = c.querySelectorAll("[aria-label='三环'] svg");
  expect(rings.length).toBe(1);
  expect(rings[0].getAttribute("aria-label")).toBe("可写率 71%，需求已定义率 88%，本月补齐进度 64%");
  expect(c.querySelector("[aria-label='三环']").textContent).toContain("本月补齐 64%");
  expect(c.querySelector("[aria-label='图例']").textContent).toBe("可写勉强不能写未定义");
});
