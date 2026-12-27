// issue 1835（总成附录 F.10 续第三批）：知识全景、健康总览、保鲜与变化监测（运营指标“到期”环）五种态里尚无测试的几条。
// 接口打桩，只用虚拟数据；其余用例对照见 PR 描述。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["knowledge_admin"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles } }),
}));

const { default: KbPanorama } = await import("./KbPanorama.jsx");
const { default: KbHealth } = await import("./KbHealth.jsx");
const { default: KbOpsMetrics } = await import("./KbOpsMetrics.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["knowledge_admin"]; });
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const click = async (c, text) => {
  const b = [...c.querySelectorAll("button")].find((x) => x.textContent.trim() === text);
  await act(async () => { b.click(); });
  await tick();
};
const failOnce = (ok) => {
  let n = 0;
  return vi.fn(() => (n++ === 0 ? Promise.reject(new Error("HTTP 500")) : Promise.resolve(ok)));
};
const NO_BAD = /undefined|NaN|null/;

const LAYERS = ["依据", "方法", "实践", "样例", "行业参考"];
const PANO = (n) => ({
  view: "ontology", product: null, as_of: null, layers: LAYERS,
  domains: [{ key: "MON", name: "安全监测与运营", controls: 3, checkpoints: 9, in_view: null, new_30d: n,
    cells: { 依据: n, 方法: 0, 实践: 0, 样例: 0, 行业参考: 0 } }],
  totals: { items: n, controls: 3, checkpoints: 9, mounted_rate: n ? 80 : 0, new_30d: n, levels: {} },
  coverage: [], types: [], growth: [], reuse: { top: [], zero: 0 },
  options: { products: [], industries: [], regions: {} },
});
const DOMAINS = [{ key: "GOV", name: "治理与战略" }, { key: "MON", name: "安全监测与运营" }];
const OVERVIEW = { rules_version: "r2", updated_at: "每日 06:00",
  filters: { industries: ["银行"], regions: ["中国大陆"], products: ["SOC"], default: { product: "SOC", industry: "银行", region: "中国大陆" } },
  applied: { industry: "银行", region: "中国大陆", product: "全部" },
  combo: { product: "SOC", industry: "银行", region: "中国大陆", is_default: true },
  writable_rate: 62, writable_rate_all: 54, defined_rate: 74, banners: [],
  trend: { points: [{ date: "2026-12-05", rate: 62, rules_version: "r2" }], eta: null, target: 70 },
  domains: DOMAINS,
  cells: [{ product: "SOC", rate: 75, domains: { GOV: { writable: 1, blocked: 1, reasons: { missing: 2 } }, MON: { writable: 3 } },
    domain_rates: { GOV: 50, MON: 100 } }] };
const EMPTY_OVERVIEW = { ...OVERVIEW, writable_rate: null, writable_rate_all: null, defined_rate: null,
  trend: { points: [], eta: null, target: 70 }, cells: [], products: [] };

test("AC-kpano-03：全景接口出错显示“知识全景：这部分没取到 · 重试”，待你处理照常；重试成功出矩阵", async () => {
  stub.kbPanorama = failOnce(PANO(4));
  stub.myTasks = () => Promise.resolve({ tasks: [] });
  const c = await render(<KbPanorama />, "/kb/panorama");
  await tick();
  expect(c.textContent).toContain("知识全景：这部分没取到");
  expect(c.textContent).toContain("无事可做");
  expect(c.textContent).not.toContain("加载失败");
  await click(c, "重试");
  expect(stub.kbPanorama).toHaveBeenCalledTimes(2);
  expect(c.textContent).not.toContain("这部分没取到");
  expect(c.textContent).toContain("安全监测与运营");
});

test("AC-kpano-04：库里还没有条目——空态写“还没有…”，不出现 undefined / NaN / null", async () => {
  roles = ["consultant"];
  stub.kbPanorama = () => Promise.resolve(PANO(0));
  const c = await render(<KbPanorama />, "/kb/panorama");
  await tick();
  expect(c.textContent).toContain("知识全景");
  expect(c.textContent).toContain("还没有条目被引用");
  expect(c.textContent).not.toMatch(NO_BAD);
});

test("AC-health-02：对账数据还没返回——标题与待你处理先出，只出加载提示，不渲染热力图", async () => {
  stub.myTasks = () => Promise.resolve({ tasks: [] });
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  expect(c.querySelector("h1")?.textContent || c.textContent).toContain("健康总览");
  expect(c.textContent).toContain("无事可做");
  expect(c.textContent).toContain("加载中");
  expect(c.querySelector('[aria-label="知识健康热力图"]')).toBeNull();
});

test("AC-health-03：对账接口出错显示“健康总览：这部分没取到 · 重试”；重试成功出热力图", async () => {
  stub.kbHealthOverview = failOnce(OVERVIEW);
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  expect(c.textContent).toContain("健康总览：这部分没取到");
  expect(c.textContent).not.toContain("加载失败");
  await click(c, "重试");
  expect(stub.kbHealthOverview).toHaveBeenCalledTimes(2);
  expect(c.querySelectorAll('[aria-label="知识健康热力图"] tbody tr').length).toBe(1);
});

test("AC-health-04：还没有任何产品可算——不出现 undefined / NaN / null", async () => {
  roles = ["consultant"];
  stub.kbHealthOverview = () => Promise.resolve(EMPTY_OVERVIEW);
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  expect(c.textContent).toContain("健康总览");
  expect(c.textContent).not.toMatch(NO_BAD);
});

const RENEW0 = { published: 0, published_30d: 0, in_review: 0, drafts: 0, review_due: 0, review_due_30d: 0, retired: 0,
  searches_30d: 0, zero_hit_searches_30d: 0, by_source: {}, renew: { days: 30, handled: 0, renewed: 0, flagged: 0, by_rule: 0, by_agent: 0, pending: 0 } };

test("AC-fresh-02：近 30 天没有到期条目——“到期”环写“近 30 天没有到期条目”，不出现 undefined / NaN / null", async () => {
  stub.kbOpsMetrics = () => Promise.resolve(RENEW0);
  stub.kbHealthOverview = () => Promise.resolve({});
  const c = await render(<KbOpsMetrics />);
  await tick();
  const r = c.querySelector('[aria-label="到期复核"]').textContent;
  expect(r).toContain("到期：自动续期 0 · 待复核 0");
  expect(r).toContain("近 30 天没有到期条目");
  expect(c.textContent).not.toMatch(NO_BAD);
});

test("AC-fresh-03：运营指标取数出错显示“运营指标：这部分没取到 · 重试”；重试成功出“到期”环", async () => {
  stub.kbOpsMetrics = failOnce(RENEW0);
  stub.kbHealthOverview = () => Promise.resolve({});
  const c = await render(<KbOpsMetrics />);
  await tick();
  expect(c.textContent).toContain("运营指标：这部分没取到");
  await click(c, "重试");
  expect(c.querySelector('[aria-label="到期复核"]')).not.toBeNull();
});

test("issue 1960：护栏抽检不通过率按后端 guard_spot 显示比例与平台 / Agent 分项", async () => {
  stub.kbOpsMetrics = () => Promise.resolve({ ...RENEW0, guard_spot: { checked: 20, failed: 1, platform: { checked: 15, failed: 1 }, agent: { checked: 5, failed: 0 } } });
  stub.kbHealthOverview = () => Promise.resolve({});
  const c = await render(<KbOpsMetrics />);
  await tick();
  const g = c.querySelector('[aria-label="护栏抽检"]').textContent;
  expect(g).toContain("5%");
  expect(g).toContain("抽检 20 条，不通过 1 条");
  expect(g).toContain("平台核验 15 · Agent 审核 5");
});

test("issue 1960：护栏抽检无样本（checked=0）显示“—”与说明，不出 NaN", async () => {
  stub.kbOpsMetrics = () => Promise.resolve({ ...RENEW0, guard_spot: { checked: 0, failed: 0, platform: { checked: 0, failed: 0 }, agent: { checked: 0, failed: 0 } } });
  stub.kbHealthOverview = () => Promise.resolve({});
  const c = await render(<KbOpsMetrics />);
  await tick();
  const g = c.querySelector('[aria-label="护栏抽检"]').textContent;
  expect(g).toContain("—");
  expect(g).toContain("暂无数据");
  expect(g).not.toMatch(/NaN|undefined/);
});
