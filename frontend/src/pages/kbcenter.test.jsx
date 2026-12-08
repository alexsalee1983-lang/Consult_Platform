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

test("顾问看知识健康：只有健康总览一页，没有覆盖与缺口、库存统计页签", async () => {
  const due = vi.fn(() => Promise.resolve([]));
  Object.assign(stub, { kbStats: () => Promise.resolve(STATS), kbMeta: () => Promise.resolve(META), kbDue: due });
  const c = await render(<KbHealth />, "/kb/health?tab=cover");
  expect(texts(c, "[role=tab]")).toEqual([]);
  expect(due).not.toHaveBeenCalled();
  expect(c.textContent).not.toContain("贡献统计");
});

test("知识专家看知识健康：健康总览、库存统计（不判红绿、无缺口 TOP）、使用与反馈", async () => {
  roles = ["knowledge_expert"];
  Object.assign(stub, { kbStats: () => Promise.resolve(STATS), kbMeta: () => Promise.resolve(META), kbDue: () => Promise.resolve([]) });
  const c = await render(<KbHealth />, "/kb/health?tab=stock");
  expect(texts(c, "[role=tab]")).toEqual(["健康总览", "库存统计", "使用与反馈"]);
  expect(c.textContent).toContain("贡献统计");
  expect(c.querySelector('[aria-label="缺口 TOP"]')).toBeNull();
  expect(c.querySelector(".cov-gap, .cov-ok, .cov-weak")).toBeNull();
});


test("运行与审计按角色列页面", () => {
  const labels = (r) => systemPagesFor({ roles: r }).map((p) => p.label);
  expect(labels(["consultant"])).toEqual([]);
  expect(labels(["consultant", "project_lead"])).toEqual(["质量事件", "指标看板", "投毒处置"]);   // A92 负责人看到的是处置工作页
  expect(labels(["security_auditor"])).toEqual(["审计日志", "资料删除（只读）", "删除记录"]);   // A166 + A151
  expect(labels(["knowledge_admin"])).toEqual(["入库批次", "投毒处置", "来源与采集"]);   // #696 投毒上报并入处置页
  expect(labels(["knowledge_expert"])).toEqual(["报告疑似投毒", "来源与采集"]);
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
  expect(has(ls, "我的任务", "/my-tasks") && has(ls, "我的项目", "/projects") && has(ls, "投料箱", "/kb/intake")).toBe(true);
  expect(has(ls, "知识全景", "/kb/panorama") && has(ls, "健康总览", "/kb/health")).toBe(true);
  expect(has(ls, "缺口与补齐", "/kb/gaps") || ls.some(([t]) => t.includes("运行与审计"))).toBe(false);
  // 项目负责人：健康总览、缺口与补齐、指标看板、质量事件；项目总览不再进左栏（A139，A140 做成页内页签）
  ls = await links(["consultant", "project_lead"]);
  expect(gone(ls)).toBe(true);
  expect(has(ls, "健康总览", "/kb/health") && has(ls, "缺口与补齐", "/kb/gaps")).toBe(true);
  expect(has(ls, "指标看板", "/indicators") && has(ls, "质量事件", "/quality-incidents")).toBe(true);
  expect(ls.some(([t]) => /运行与审计|项目总览/.test(t))).toBe(false);
  // 知识专家：我的任务、知识全景、健康总览（只读）、缺口与补齐、投料箱；无项目交付
  ls = await links(["knowledge_expert"]);
  expect(gone(ls)).toBe(true);
  expect(has(ls, "投料箱", "/kb/intake") && has(ls, "健康总览", "/kb/health") && has(ls, "缺口与补齐", "/kb/gaps")).toBe(true);
  expect(has(ls, "我的项目", "/projects")).toBe(false);
  // 知识管理员：健康总览、投料箱；无项目交付
  ls = await links(["knowledge_admin"]);
  expect(gone(ls)).toBe(true);
  expect(has(ls, "健康总览", "/kb/health") && has(ls, "投料箱", "/kb/intake")).toBe(true);
  expect(has(ls, "我的项目", "/projects")).toBe(false);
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
  cells: [{ product: "SOC", rate: 75, domains: { GOV: { writable: 1, blocked: 1, reasons: { missing: 2 } }, IAM: { undefined: 2 }, MON: { writable: 3 } } },
    { product: "IRE", rate: 50, domains: { GOV: { writable: 1, weak: 1, reasons: { stale: 1 } }, IAM: { undefined: 1 }, MON: { writable: 2 } } }] };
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

test("六期 A64 健康总览首屏：一个数 + 需求已定义率 + 趋势与口径变更标记 + 产品 × 域热力图 + 筛选", async () => {
  roles = ["knowledge_admin"];
  const ov = vi.fn(() => Promise.resolve(OVERVIEW));
  Object.assign(stub, { kbHealthOverview: ov });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  expect(c.querySelector('[role=tab][aria-selected="true"]').textContent).toBe("健康总览");
  expect(texts(c, "[role=tab]")).not.toContain("覆盖与缺口");
  const big = c.querySelector('[aria-label="可写率"]').textContent;
  expect(big).toContain("62%");
  expect(big).toContain("30 天 ↑ 9 · 趋势向好，预计 1 月中下旬到 70%");
  expect(big).toContain("需求已定义 74%");
  expect(c.textContent).toContain("可写率（SOC × 银行 × 中国大陆，默认组合）");   // B78：按所选组合，不按近期项目加权
  expect(c.textContent).not.toMatch(/近期可写率|商机|近期涉及/);
  expect(texts(c, 'select[aria-label="行业"] option')[0]).toBe("默认 · 银行");
  expect(c.querySelector('[aria-label="趋势"]').textContent).toBe("11-28 口径 r1→r2");
  const hm = c.querySelector('[aria-label="知识健康热力图"]');
  expect(texts(hm, "thead th")).toEqual(["", "治理与战略", "身份与访问", "安全监测与运营"]);
  // A137（X18）：颜色 = 三态，大字 = 可写章节 / 影响章节，角标 = 原因；格内不打分，百分比只在行头与顶部汇总
  expect(hm.querySelector('button[aria-label="SOC × 治理与战略 不能写"]').textContent).toBe("1/2不能写没有");
  expect(hm.querySelector('button[aria-label="IRE × 治理与战略 勉强能写"]').textContent).toBe("1/2勉强过时");
  expect(hm.querySelector('button[aria-label="SOC × 安全监测与运营 可写"]').textContent).toBe("3/3可写");
  expect(texts(hm, "th.hm-p")).toEqual(["SOC可写率 75%", "IRE可写率 50%"]);
  expect(hm.querySelector("tbody td").textContent).not.toContain("%");
  expect(hm.querySelector('button[aria-label^="SOC × 身份与访问"]')).toBeNull();   // 需求未定义的灰格不可点
  expect(c.querySelector('[aria-label="图例"]').textContent).toContain("需求未定义 2 格");
  expect(c.querySelector('[aria-label="图例"]').textContent).toContain("角标 = 原因（没有 / 过时 / 不可信 / 找不到）");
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

test("六期 A64 红线指标异常才出横幅（编造条款号 > 0、依据层可用率 < 95%）", async () => {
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

test("54-v4 F08：知识管理员、咨询业务负责人、知识专家点格跳缺口与补齐，带筛选只显示该格", async () => {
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

test("54-v4 F11/F12：项目经理、顾问点格只看状态与受影响章节，没有批次、要人做的、明细和任何链接", async () => {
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

test("六期 A64 抽屉（地址带 cell 开）：三态与原因、要人做的、平台在补、依据条款清单 n/m、槽位明细、去补；✕ 关闭", async () => {
  roles = ["knowledge_admin"];
  const cell = vi.fn(() => Promise.resolve(CELL));
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve(OVERVIEW), kbHealthCell: cell });
  const c = await render(<KbHealth />, "/kb/health?industry=银行&cell=SOC:GOV");
  await tick();
  expect(cell).toHaveBeenLastCalledWith({ industry: "银行", product: "SOC", domain: "GOV" });
  const d = c.querySelector('dialog[aria-label="SOC × 治理与战略"]');
  expect(d.textContent).toContain("不能写 （银行 · 中国大陆） · 影响 D4 第 3 章、D5 第 2 章");
  expect(d.textContent).toContain("BANK-A 12-15 立项要用 · 原因：没有 2 处、不可信 1 处、即将生效 1 处");
  expect(d.textContent).toContain("电力 · 中国大陆：勉强能写（GRID-B 业务机会）");
  expect(d.querySelector('[aria-label="要人做的"] .cap').textContent).toBe("要人做的（2 件，约 30 分钟）");
  expect(d.textContent).toContain("平台在补 3 项，预计 12-09 前完成，不用管");
  expect(texts(d, "summary")).toEqual(["依据条款清单 5/7（缺 2 条，1 条 2027-03-01 生效）", "槽位明细（方法 1/2 · 实践 0/1）"]);
  expect(texts(d, '[aria-label="依据条款清单"] li')[1]).toBe("条款乙缺 · 没有");
  expect([...d.querySelectorAll('[aria-label="去补"] a')].map((a) => [a.textContent, a.getAttribute("href")]))
    .toEqual([["采集", "/kb/sources"], ["投料箱", "/kb/intake"], ["找专家", "/my-tasks"]]);
  await act(async () => { d.querySelector('button[aria-label="关闭"]').click(); });
  expect(c.querySelector("dialog")).toBeNull();
});

test("六期 A64/A98 联调：接口报错不再回落示意数据；只有 ?demo=1 演示模式用示意数据并标明，地址带 cell 直接开抽屉", async () => {
  roles = ["knowledge_admin"];
  const err = () => Promise.reject(Object.assign(new Error("HTTP 404"), { status: 404 }));
  Object.assign(stub, { kbHealthOverview: vi.fn(err), kbHealthCell: vi.fn(err) });
  let c = await render(<KbHealth />, "/kb/health");
  await tick();
  expect(c.textContent).not.toContain("示意");
  expect(c.querySelector('[aria-label="知识健康热力图"]')).toBeNull();
  stub.kbHealthOverview.mockClear();
  c = await render(<KbHealth />, "/kb/health?demo=1&cell=SOC:GOV");
  await tick(); await tick();
  expect(stub.kbHealthOverview).not.toHaveBeenCalled();
  expect(c.textContent).toContain("演示数据");
  expect(c.querySelectorAll('[aria-label="知识健康热力图"] tbody tr').length).toBe(5);
  expect(c.querySelector('dialog[aria-label="SOC × 治理与战略"]').textContent).toContain("依据条款清单 5/7");
});

test("六期 B57 健康总览只加一行试写校准入口：上次校准日期 · 偏差 n 格 · 待审建议（去我的任务）", async () => {
  roles = ["knowledge_admin"];
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve(OVERVIEW),
    kbTrialCalibration: () => Promise.resolve({ last: { date: "2026-12-01", deviated: 2, judged: 6, rules_version: "r1" }, pending: 1, cards: [] }) });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  const line = c.querySelector('[aria-label="试写校准"]');
  expect(line.textContent).toBe("上次校准：2026-12-01 · 偏差 2/6 格 · 待审建议 1 项 →");
  expect(line.querySelector("a").getAttribute("href")).toBe("/my-tasks");
});

test("六期 B57 尚未校准、无待审建议时只显示状态，不给入口", async () => {
  roles = ["knowledge_admin"];
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve(OVERVIEW),
    kbTrialCalibration: () => Promise.resolve({ last: null, pending: 0, cards: [] }) });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  const line = c.querySelector('[aria-label="试写校准"]');
  expect(line.textContent).toBe("上次校准：尚未校准 · 无待审建议");
  expect(line.querySelector("a")).toBeNull();
});

test("六期 A91（F11/F12）：顾问、项目经理从项目行点开只到格子状态抽屉，不出采集、投料箱等去补链接", async () => {
  for (const [r, links] of [[["consultant"], 0], [["knowledge_admin"], 1]]) {
    roles = r;
    const c = await render(<KbHealth />, "/kb/health?demo=1&cell=SOC:GOV");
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
