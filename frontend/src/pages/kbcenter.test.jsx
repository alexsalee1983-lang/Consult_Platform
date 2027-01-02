// 五期 A52 知识中心页面重组：侧栏只留人要用的页面，知识健康按角色给明细，运行与审计按角色列卡片。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["consultant"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles } }),
}));

const { default: KbHealth } = await import("./KbHealth.jsx");
const { systemPagesFor } = await import("./SystemHub.jsx");
const { default: Sidebar } = await import("../components/Sidebar.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["consultant"]; });

const STATS = { published: 3, in_review: 0, drafts: 0, review_due: 0, review_due_30d: 0, zero_hit_searches_30d: 0,
  searches_30d: 0, published_30d: 0, retired: 0, by_source: {}, coverage: {}, matrix: [], gaps: [], stages: ["通用"] };
const META = { industries: ["银行"], stages: ["通用"], doc_types: {}, products: {} };
const texts = (c, sel) => [...c.querySelectorAll(sel)].map((x) => x.textContent);

test("顾问看知识健康：总览 + 月度计划（issue 2073 按 v10 只读放开），没有覆盖与缺口、库存统计页签", async () => {
  const due = vi.fn(() => Promise.resolve([]));
  Object.assign(stub, { kbStats: () => Promise.resolve(STATS), kbMeta: () => Promise.resolve(META), kbDue: due });
  const c = await render(<KbHealth />, "/kb/health?tab=cover");
  expect(texts(c, "[role=tab]")).toEqual(["总览", "月度计划"]);
  expect(due).not.toHaveBeenCalled();
  expect(c.textContent).not.toContain("贡献统计");
});

test("A141：知识专家看知识健康只剩健康总览（A191 加回月度计划页签）；旧库存统计、使用与反馈页签跳到知识全景", async () => {
  roles = ["knowledge_expert"];
  const c = await render(<KbHealth />, "/kb/health");
  expect(texts(c, "[role=tab]")).toEqual(["总览", "月度计划"])   // A191：月度计划页签接回;
  expect(c.textContent).not.toContain("贡献统计");
});


test("A142 系统块按角色列页面（取消运行与审计中转）", () => {
  const labels = (r) => systemPagesFor({ roles: r }).map((p) => p.label);
  expect(labels(["consultant"])).toEqual([]);
  expect(labels(["consultant", "project_lead"])).toEqual(["指标看板", "质量事件"]);
  expect(labels(["security_auditor"])).toEqual(["审计日志", "资料删除（只读）"]);   // A166；#1152 D38 删除记录在审计日志页签里
  expect(labels(["knowledge_admin"])).toEqual(["知识运营"]);   // 来源与采集 · 入库批次 · 投毒处置 · 运营指标 四页签
  expect(labels(["knowledge_expert"])).toEqual([]);   // 疑似投毒在条目上报告
});

test("A95/A139 侧栏按总成 2.1 角色表：审批队列、专家工作台不再单列；左栏 v3 知识中心 4 项按角色", async () => {
  const links = async (r) => {
    roles = r;
    const c = await render(<Sidebar />);
    const out = [...c.querySelectorAll("nav a")].map((a) => [a.textContent, a.getAttribute("href")]);
    act(() => root.unmount()); el.remove();
    el = document.body.appendChild(document.createElement("div")); root = createRoot(el);
    return out;
  };
  const has = (ls, label, href) => ls.some(([t, h]) => t.includes(label) && h === href);
  const gone = (ls) => !ls.some(([t, h]) => /审批队列|专家工作台|知识地图|就绪度看板|规划与规则|知识检索/.test(t) || h === "/kb/review" || h === "/kb/bench");
  // 顾问：我的任务、我的项目、知识全景、健康总览（只读，六期 A170）、投料箱；不见缺口与补齐、系统块（A139 取消“运行与审计”中转）
  let ls = await links(["consultant"]);
  expect(gone(ls)).toBe(true);
  expect(has(ls, "我的任务", "/my-tasks") && has(ls, "项目列表", "/projects") && has(ls, "投料箱", "/kb/intake")).toBe(true);
  expect(has(ls, "知识全景", "/kb/panorama") && has(ls, "健康总览", "/kb/health")).toBe(true);
  expect(has(ls, "缺口与补齐", "/kb/gaps") || ls.some(([t]) => t.includes("运行与审计"))).toBe(false);
  // 项目负责人：健康总览、缺口与补齐、指标看板、质量事件；issue 2071（60-v10）起项目总览、资料删除回到左栏
  ls = await links(["consultant", "project_lead"]);
  expect(gone(ls)).toBe(true);
  expect(has(ls, "健康总览", "/kb/health") && has(ls, "缺口与补齐", "/kb/gaps")).toBe(true);
  expect(has(ls, "指标看板", "/indicators") && has(ls, "质量事件", "/quality-incidents")).toBe(true);
  expect(ls.some(([t]) => /运行与审计/.test(t))).toBe(false);
  expect(has(ls, "项目总览", "/portfolio") && has(ls, "资料删除", "/deletions")).toBe(true);
  // 知识专家：我的任务、知识全景、健康总览（只读）、缺口与补齐、投料箱；无项目交付
  ls = await links(["knowledge_expert"]);
  expect(gone(ls)).toBe(true);
  expect(has(ls, "投料箱", "/kb/intake") && has(ls, "健康总览", "/kb/health") && has(ls, "缺口与补齐", "/kb/gaps")).toBe(true);
  expect(has(ls, "项目列表", "/projects")).toBe(false);
  // 知识管理员：健康总览、投料箱；无项目交付
  ls = await links(["knowledge_admin"]);
  expect(gone(ls)).toBe(true);
  expect(has(ls, "健康总览", "/kb/health") && has(ls, "投料箱", "/kb/intake")).toBe(true);
  expect(has(ls, "项目列表", "/projects")).toBe(false);
  // 六期 A141：知识全景全体业务角色可见
  for (const r of [["consultant"], ["project_lead"], ["knowledge_expert"], ["knowledge_admin"]]) {
    expect(has(await links(r), "知识全景", "/kb/panorama"), r[0]).toBe(true);
  }
});

// 六期 A64（含 A98）：健康总览只取 B70 对账（GET /api/kb/health/overview、/cell），按示意 32 A～C
const DOMAINS = [{ key: "GOV", name: "治理与战略" }, { key: "IAM", name: "身份与访问" }, { key: "MON", name: "安全监测与运营" }];
const OVERVIEW = { rules_version: "r2", updated_at: "每日 06:00",
  filters: { industries: ["银行", "电力"], regions: ["中国大陆"], products: ["SOC", "IRE"], default: { product: "SOC", industry: "银行", region: "中国大陆" } },
  applied: { industry: "银行", region: "中国大陆", product: "全部" },
  combo: { product: "SOC", industry: "银行", region: "中国大陆", is_default: true },
  writable_rate: 62, writable_rate_all: 54, defined_rate: 74, banners: [],
  trend: { points: [{ date: "2026-11-05", rate: 53, rules_version: "r1" }, { date: "2026-11-28", rate: 58, rules_version: "r2" },
    { date: "2026-12-05", rate: 62, rules_version: "r2" }], eta: "1 月中下旬", target: 70 },
  domains: DOMAINS,
  cells: [{ product: "SOC", rate: 75, domains: { GOV: { writable: 1, blocked: 1, reasons: { missing: 2 } }, IAM: { undefined: 2 }, MON: { writable: 3 } },
    domain_rates: { GOV: 50, IAM: null, MON: 100 } },
    { product: "IRE", rate: 50, domains: { GOV: { writable: 1, weak: 1, reasons: { stale: 1 } }, IAM: { undefined: 1 }, MON: { writable: 2 } },
      domain_rates: { GOV: 50, IAM: null, MON: 100 } }] };
const CELL = { product: "SOC", domain: "GOV", scope: "银行 · 中国大陆", state: "blocked", chapters: ["D4 第 3 章", "D5 第 2 章"],
  needed_by: "BANK-A 12-15 立项要用", reasons: { missing: 2, untrusted: 1, upcoming: 1 },
  other_scopes: [{ scope: "电力 · 中国大陆", state: "weak", note: "GRID-B 业务机会" }],
  todo: [{ action: "认可", what: "公司做法", who: "SOC 专家", minutes: 15, fill: "expert" }, { action: "访谈", what: "常见异议", who: "项目顾问", minutes: 15 }],
  platform_filling: { count: 3, eta: "12-09" },
  basis: { have: 5, need: 7, items: [{ clause: "条款甲", state: "ok" }, { clause: "条款乙", state: "missing", reason: "missing" },
    { clause: "条款丙", state: "weak", reason: "upcoming", effective: "2027-03-01" }] },
  slots: [{ layer: "method", title: "方法一", state: "ok" }, { layer: "method", title: "方法二", state: "weak", reason: "stale" },
    { layer: "practice", title: "做法一", state: "missing", reason: "missing" }],
  fill: ["collect", "intake", "expert"] };
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

test("AC-health-01 / AC-health-08 / 六期 A64 健康总览首屏：一个数 + 需求已定义率 + 趋势与口径变更标记 + 产品 × 域热力图 + 筛选", async () => {
  roles = ["knowledge_admin"];
  const ov = vi.fn(() => Promise.resolve(OVERVIEW));
  Object.assign(stub, { kbHealthOverview: ov });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  expect(texts(c, "[role=tab]")).toEqual(["总览", "月度计划"]);   // A141 后只剩健康总览；A191 月度计划页签接回
  // issue 2617（v10.2）：顶部“健康总览”大卡删去；可写率、需求已定义率在同心三环，组合并进页头芯片（B78：按所选组合）
  expect(c.querySelector('section[aria-label="健康总览"]')).toBeNull();
  expect(c.querySelector(".cap").textContent).toBe("知识中心 · 能不能写");
  expect(c.querySelector('[aria-label="组合"] .u-chip').textContent).toBe("SOC × 银行 × 中国大陆");
  expect(c.querySelector('[aria-label="三环"] svg').getAttribute("aria-label")).toContain("可写率 62%，需求已定义率 74%");
  expect(c.querySelector('select[aria-label="行业"]')).toBeNull();   // 点芯片才展开下拉
  await act(async () => { c.querySelector('[aria-label="组合"] .u-chip').click(); });
  expect(c.textContent).not.toMatch(/近期可写率|商机|近期涉及/);
  expect(texts(c, 'select[aria-label="行业"] option')[0]).toBe("默认 · 银行");
  expect(c.querySelector('[aria-label="趋势"]')).toBeNull();   // 旧趋势条删去，30 天趋势看双线图
  const hm = c.querySelector('[aria-label="知识健康热力图"]');
  expect(texts(hm, "thead th")).toEqual(["", "治理与战略", "身份与访问", "安全监测与运营"]);
  // A137（X18）：颜色 = 三态，大字 = 可写章节 / 影响章节，角标 = 原因；格内不打分，百分比只在行头与顶部汇总
  expect(hm.querySelector('button[aria-label="SOC × 治理与战略 不能写"]').textContent).toBe("1/2不能写没有");
  expect(hm.querySelector('button[aria-label="IRE × 治理与战略 勉强"]').textContent).toBe("1/2勉强过时");
  expect(hm.querySelector('button[aria-label="SOC × 安全监测与运营 可写"]').textContent).toBe("3/3可写");
  expect(texts(hm, "th.hm-p")).toEqual(["SOC可写率 75%", "IRE可写率 50%"]);
  expect(hm.querySelector("tbody td").textContent).not.toContain("%");
  expect(hm.querySelector('button[aria-label^="SOC × 身份与访问"]')).toBeNull();   // 需求未定义的灰格不可点
  expect(c.querySelector('[aria-label="按产品 × 域看"]').textContent).toContain("未定义 2 格");   // #2566 v10.2：产品 × 域表折叠为第二张表
  expect(c.querySelector('[aria-label="图例"]').textContent).toBe("可写勉强不能写未定义");   // v10.2 图例文案
  expect(c.textContent).not.toMatch(/⛔|够不够/);   // 54-v4 禁用词
  expect(c.querySelector('[role=alert]')).toBeNull();   // 平时没有横幅
  expect(c.textContent).not.toContain("示意数据");
  await act(async () => {
    const s = c.querySelector('select[aria-label="行业"]');
    s.value = "银行"; s.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await tick();
  expect(ov).toHaveBeenLastCalledWith({ industry: "银行" });
});

test("K3（54-v4 health）：页名健康总览、无月度计划 / 回流汇总 / 规则卡计数、依据层可用率常驻、缺口去向块", async () => {
  roles = ["knowledge_admin"];
  const board = vi.fn(() => Promise.resolve({ flow: { pool: 6, agent: 2, review: 1, human: 3 },
    rows: [{ id: 1, who: "知识管理员", fix: "来源确认", key: "GB/T 虚拟-1", cell: "SOC:GOV", waited_days: 9 },
      { id: 2, who: "陈岩", fix: "萃取题", key: "slot:SOC:x", cell: "SOC:MON", waited_days: 2 },
      { id: 3, who: "陈岩", fix: "征集", key: "slot:SOC:y", cell: "", waited_days: 0 }] }));
  const plan = vi.fn(() => new Promise(() => {}));
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve({ ...OVERVIEW, basis_rate: 91, basis_target: 95 }),
    kbGapBoard: board, kbMonthPlan: plan, kbRevisionMonthly: plan, kbRuleCardCounts: plan });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  expect(c.querySelector("h1").textContent).toBe("健康总览");
  expect(c.textContent).not.toMatch(/知识健康|月度知识建设|回流学习|规则卡/);
  expect(plan).not.toHaveBeenCalled();
  expect(c.querySelector('[aria-label="三环"]').textContent).toContain("依据层可用 91%（门槛 95%）");
  // #2566 v10.2：“缺口去向”块由“先补这几格”（overview.focus，与缺口列表同一数据源）取代，不再另取缺口看板
  expect(c.querySelector('[aria-label="缺口去向"]')).toBeNull();
  expect(board).not.toHaveBeenCalled();
});

test("K3：顾问看健康总览也有依据层可用率，但不出缺口去向、不取缺口数据", async () => {
  const board = vi.fn(() => Promise.resolve({ flow: {}, rows: [] }));
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve({ ...OVERVIEW, basis_rate: 97, basis_target: 95 }), kbGapBoard: board });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  expect(c.querySelector('[aria-label="三环"]').textContent).toContain("依据层可用 97%（门槛 95%）");
  expect(c.querySelector('[aria-label="缺口去向"]')).toBeNull();
  expect(board).not.toHaveBeenCalled();
});

test("AC-health-12：六期 A64 红线指标异常才出横幅（编造条款号 > 0、依据层可用率 < 95%）", async () => {
  roles = ["knowledge_admin"];
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve({ ...OVERVIEW, banners: [
    { kind: "basis_rate", text: "依据层可用率 91% 低于 95%" },
    { kind: "fabricated", text: "近 30 天签署交付件有编造条款号 1 次" }] }) });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  const al = texts(c, "[role=alert]");
  expect(al.length).toBe(2);
  expect(al[0]).toContain("依据层可用率 91% 低于 95%");
  // B70 横幅只给 kind 与 text，去处理入口按 kind 补：依据层缺口走采集，编造条款号进我的任务（规则校准卡）
  expect([...c.querySelectorAll("[role=alert] a")].map((a) => a.getAttribute("href"))).toEqual(["/kb/sources", "/my-tasks"]);
});

function Where() {
  const { pathname, search } = useLocation();
  return <div aria-label="当前地址">{decodeURIComponent(pathname + search)}</div>;
}

test("AC-health-06 / 54-v4 F08：知识管理员、咨询业务负责人、知识专家点格跳缺口与补齐，带筛选只显示该格", async () => {
  for (const r of [["knowledge_admin"], ["project_lead"], ["knowledge_expert"]]) {
    roles = r;
    Object.assign(stub, { kbHealthOverview: () => Promise.resolve(OVERVIEW) });
    const c = await render(<Routes><Route path="/kb/health" element={<KbHealth />} /><Route path="/kb/gaps" element={<Where />} /></Routes>,
      "/kb/health?industry=银行");
    await tick();
    await act(async () => { c.querySelector('button[aria-label^="SOC × 治理与战略"]').click(); });
    expect(c.querySelector('[aria-label="当前地址"]').textContent).toBe("/kb/gaps?industry=银行&cell=SOC:GOV");
    act(() => root.unmount()); el.remove();
  }
  roles = ["knowledge_admin"];
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); });
});

test("AC-health-07 / 54-v4 F11/F12：项目经理、顾问点格只看状态与受影响章节，没有批次、要人做的、明细和任何链接", async () => {
  roles = ["consultant"];
  const cell = vi.fn(() => Promise.resolve(CELL));
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve(OVERVIEW), kbHealthCell: cell });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  await act(async () => { c.querySelector('button[aria-label^="SOC × 治理与战略"]').click(); });
  await tick();
  const d = c.querySelector('dialog[aria-label="SOC × 治理与战略"]');
  expect(d.textContent).toContain("不能写 （银行 · 中国大陆）");
  expect(d.textContent).toContain("受影响章节：D4 第 3 章、D5 第 2 章");
  expect(d.querySelectorAll("a, summary, [aria-label=\"要人做的\"], [aria-label=\"去补\"]").length).toBe(0);
  expect(d.textContent).not.toMatch(/平台在补|BANK-A|原因|GRID-B/);
});

test("六期 A64 抽屉（地址带 cell 开）：三态与原因、平台在补、依据条款清单 n/m、槽位明细、去补；✕ 关闭", async () => {
  roles = ["knowledge_admin"];
  const cell = vi.fn(() => Promise.resolve(CELL));
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve(OVERVIEW), kbHealthCell: cell });
  const c = await render(<KbHealth />, "/kb/health?industry=银行&cell=SOC:GOV");
  await tick();
  expect(cell).toHaveBeenLastCalledWith({ industry: "银行", product: "SOC", domain: "GOV" });
  const d = c.querySelector('dialog[aria-label="SOC × 治理与战略"]');
  expect(d.textContent).toContain("不能写 （银行 · 中国大陆） · 影响 D4 第 3 章、D5 第 2 章");
  expect(d.textContent).toContain("BANK-A 12-15 立项要用 · 原因：没有 2 处、不可信 1 处、即将生效 1 处");
  expect(d.textContent).toContain("电力 · 中国大陆：勉强（GRID-B 业务机会）");
  expect(d.querySelector('[aria-label="要人做的"]')).toBeNull();   // issue 2073：v10 与总成都无“要人做的”，删
  expect(d.textContent).not.toMatch(/要人做的|约 \d+ 分钟/);
  expect(d.textContent).toContain("平台在补 3 项，预计 12-09 前完成，不用管");
  expect(texts(d, "summary")).toEqual(["依据条款清单 5/7（缺 2 条，1 条 2027-03-01 生效）"]);   // issue 2617：槽位明细删去（v10.2 无）
  expect(texts(d, '[aria-label="依据条款清单"] li')[1]).toBe("条款乙缺 · 没有");
  expect([...d.querySelectorAll('[aria-label="去补"] a')].map((a) => [a.textContent, a.getAttribute("href")]))
    .toEqual([["采集", "/kb/sources"], ["投料箱", "/kb/intake"], ["找专家", "/my-tasks"]]);
  await act(async () => { d.querySelector('button[aria-label="关闭"]').click(); });
  expect(c.querySelector("dialog")).toBeNull();
});

test("A191 D-01：接口报错照实显示错误，不回落示意数据；?demo=1 不再有演示模式，照样取真实对账", async () => {
  roles = ["knowledge_admin"];
  const err = () => Promise.reject(Object.assign(new Error("HTTP 404"), { status: 404 }));
  Object.assign(stub, { kbHealthOverview: vi.fn(err), kbHealthCell: vi.fn(err) });
  let c = await render(<KbHealth />, "/kb/health");
  await tick();
  expect(c.textContent).not.toContain("示意");
  expect(c.querySelector('[aria-label="知识健康热力图"]')).toBeNull();
  stub.kbHealthOverview.mockClear();
  act(() => root.unmount()); el.remove();
  stub.kbHealthOverview = vi.fn(() => Promise.resolve(OVERVIEW));
  c = await render(<KbHealth />, "/kb/health?demo=1");
  await tick();
  expect(stub.kbHealthOverview).toHaveBeenCalledTimes(1);
  expect(c.textContent).not.toContain("演示数据");
  expect(c.querySelectorAll('[aria-label="知识健康热力图"] tbody tr').length).toBe(2);
});

test("AC-health-01：A191 健康总览四类图表——三环、30 天走势、各域可写率雷达、逐产品可写率，数字全取接口", async () => {
  roles = ["knowledge_admin"];
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve({ ...OVERVIEW, basis_rate: 91, basis_target: 95 }) });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  // issue 2617（v10.2）：一个同心三环——可写率 · 需求已定义率 · 本月补齐进度；依据层可用率在图例，低于门槛标红
  const rings = c.querySelectorAll('[aria-label="三环"] svg[role=img]:not(.spark)');
  expect([...rings].map((r) => r.getAttribute("aria-label"))).toEqual(["可写率 62%，需求已定义率 74%，本月补齐进度 —"]);
  expect(rings[0].querySelectorAll("circle").length).toBe(3 + 2);   // 三条底环 + 有数的两环
  expect(c.querySelector('[aria-label="三环"] .lt-r').textContent).toBe("依据层可用 91%（门槛 95%）");
  const tr = c.querySelector('[aria-label="30 天走势"]');
  expect(tr.querySelector("svg polyline").getAttribute("points").split(" ")).toHaveLength(3);
  const rd = c.querySelector('[aria-label="各域可写率"]');
  expect(rd.textContent).toContain("SOC");
  expect(texts(rd, "svg text")).toEqual(["治理与战略", "身份与访问", "安全监测与运营"]);
  expect([...rd.querySelectorAll("circle[data-light]")].map((x) => x.dataset.light)).toEqual(["y", "g", "ok"]);
  const bars = c.querySelector('[aria-label="逐产品可写率"]');
  expect(texts(bars, ".sb")).toEqual(["SOC75%", "IRE50%"]);
  expect([...bars.querySelectorAll(".hbar > i")].map((x) => x.className)).toEqual(["bg-a", "bg-a"]);   // 75%、50%：同 rateTone，琥珀
  expect(c.textContent).not.toContain("演示数据");
});

test("A191 perf：试写校准与对账并发取，不等对账返回（2566 号单：缺口看板不再另取）", async () => {
  roles = ["knowledge_admin"];
  const trial = vi.fn(() => new Promise(() => {}));
  const board = vi.fn(() => new Promise(() => {}));
  Object.assign(stub, { kbHealthOverview: () => new Promise(() => {}), kbTrialCalibration: trial, kbGapBoard: board });
  await render(<KbHealth />, "/kb/health");
  expect(trial).toHaveBeenCalledTimes(1);
  expect(board).not.toHaveBeenCalled();
});

test("A191 第五节 #9 / issue 2073（按 v10）：月度计划页签所有人可见只读；顾问也出页签", async () => {
  roles = ["knowledge_admin"];
  const plan = vi.fn(() => new Promise(() => {}));
  Object.assign(stub, { kbHealthOverview: () => new Promise(() => {}), kbMonthPlan: plan, kbRevisionMonthly: plan });
  const c = await render(<KbHealth />, "/kb/health?tab=plan");
  expect(texts(c, "[role=tab]")).toEqual(["总览", "月度计划"]);
  expect(c.querySelector('[role=tab][aria-selected="true"]').textContent).toBe("月度计划");
  expect(plan).toHaveBeenCalledTimes(2);
  act(() => root.unmount()); el.remove();
  roles = ["consultant"];
  plan.mockClear();
  const c2 = await render(<KbHealth />, "/kb/health?tab=plan");
  expect(texts(c2, "[role=tab]")).toEqual(["总览", "月度计划"]);
  expect(c2.querySelector('[role=tab][aria-selected="true"]').textContent).toBe("月度计划");
  expect(plan).toHaveBeenCalledTimes(2);
});

test("AC-health-10：六期 B57 健康总览只加一行试写校准入口：上次校准日期 · 偏差 n 格 · 待审建议（去我的任务）", async () => {
  roles = ["knowledge_admin"];
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve(OVERVIEW),
    kbTrialCalibration: () => Promise.resolve({ last: { date: "2026-12-01", deviated: 2, judged: 6, rules_version: "r1" }, pending: 1, cards: [] }) });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  // issue 2617（v10.2 页脚）：试写校准并进页脚一句，待审建议卡在“我的任务”
  expect(c.querySelector('[aria-label="试写校准"]')).toBeNull();
  expect(c.querySelector('[aria-label="图下注"]').textContent).toContain("每月试写校准偏差 33.3%（阈值 5%） · 超过阈值");
});

test("AC-health-10：六期 B57 尚未校准、无待审建议时只显示状态，不给入口", async () => {
  roles = ["knowledge_admin"];
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve(OVERVIEW),
    kbTrialCalibration: () => Promise.resolve({ last: null, pending: 0, cards: [] }) });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  const line = c.querySelector('[aria-label="图下注"]');
  expect(line.textContent).toContain("尚未试写校准");
  expect(line.querySelector("a")).toBeNull();
});

test("六期 A91（F11/F12）：顾问、项目经理从项目行点开只到格子状态抽屉，不出采集、投料箱等去补链接", async () => {
  for (const [r, links] of [[["consultant"], 0], [["knowledge_admin"], 1]]) {
    roles = r;
    Object.assign(stub, { kbHealthOverview: () => Promise.resolve(OVERVIEW), kbHealthCell: () => Promise.resolve(CELL) });
    const c = await render(<KbHealth />, "/kb/health?cell=SOC:GOV");
    await tick(); await tick();
    const dr = c.querySelector('dialog[aria-label="SOC × 治理与战略"]');
    // 54-v4 F11/F12：顾问、项目经理只看状态与受影响章节，不出条款与槽位明细
    if (links) expect(dr.textContent).toContain("依据条款清单");
    else { expect(dr.textContent).toContain("受影响章节"); expect(dr.textContent).not.toContain("依据条款清单"); }
    expect(dr.querySelectorAll('a[href="/kb/sources"], a[href="/kb/intake"]').length > 0).toBe(links > 0);
    expect(!!dr.querySelector('[aria-label="去补"]')).toBe(links > 0);
    act(() => root.unmount()); el.remove();
  }
  roles = ["consultant"];
  await render(<KbHealth />, "/kb/health");
});

test("2224 号 总成 6.2：默认组合由业务负责人设定——负责人见“设定默认组合”入口，其他角色只读", async () => {
  for (const [r, has] of [[["project_lead"], true], [["knowledge_admin"], false], [["consultant"], false]]) {
    roles = r;
    Object.assign(stub, { kbHealthOverview: () => Promise.resolve(OVERVIEW) });
    const c = await render(<KbHealth />, "/kb/health");
    await tick();
    const a = [...c.querySelectorAll("a")].find((x) => x.textContent.includes("设定默认组合"));
    expect(!!a).toBe(has);
    if (a) expect(a.getAttribute("href")).toBe("/settings/rules?tab=kb");
    act(() => root.unmount()); el.remove();
  }
  roles = ["consultant"];
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); });
});
