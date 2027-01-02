// #2323（总成附录 F.10 追踪，kb 组）：已有测试没完整覆盖 Then 的几条验收用例；接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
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

const { default: KbPanorama } = await import("./KbPanorama.jsx");
const { default: KbHealth } = await import("./KbHealth.jsx");
const { default: KbOpsMetrics } = await import("./KbOpsMetrics.jsx");
const { FORBIDDEN_WORDS } = await import("../kbPanorama.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["consultant"]; });
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
function Where() {
  const { pathname, search } = useLocation();
  return <div aria-label="当前地址">{decodeURIComponent(pathname + search)}</div>;
}

const LAYERS = ["依据", "方法", "实践", "样例", "行业参考"];
const dom = (key, name, cells) => ({ key, name, controls: 3, checkpoints: 9, in_view: null, new_30d: 1, cells });
const PANO = {
  view: "ontology", product: null, as_of: null, layers: LAYERS,
  domains: [dom("GOV", "治理与战略", { 依据: 10, 方法: 5, 实践: 5, 样例: 0, 行业参考: 1 }),
    dom("MON", "安全监测与运营", { 依据: 20, 方法: 10, 实践: 0, 样例: 2, 行业参考: 0 })],
  totals: { items: 53, controls: 6, checkpoints: 18, mounted_rate: 80, new_30d: 2, levels: {} },
  coverage: [], types: [], growth: [], reuse: { top: [], zero: 0 },
  options: { products: [{ code: "SOC", name: "SOC 评估" }], industries: ["银行"], regions: {} },
};

test("AC-kpano-01：页头“知识全景”；无待办写“无事可做 · 下一步：点领域行看本域缺口”；热力格深浅只随条数变；无测评认证结论用语", async () => {
  stub.kbPanorama = () => Promise.resolve(PANO);
  stub.myTasks = () => Promise.resolve({ tasks: [] });
  const c = await render(<KbPanorama />, "/kb/panorama");
  await tick();
  expect(c.querySelector("h1")?.textContent || c.textContent).toContain("知识全景");
  expect(c.querySelector("section[aria-label='待你处理']").textContent).toContain("无事可做 · 下一步：点领域行看本域缺口");
  const t = c.querySelector("table[aria-label='知识全景矩阵']");
  expect([...t.querySelectorAll("thead th")].map((x) => x.textContent).join("|")).toContain("依据");
  const rows = [...t.querySelectorAll("tbody tr")].filter((r) => r.querySelector("td.hm-c"));
  expect(rows.length).toBe(2);
  const p = (r) => [...r.querySelectorAll("td.hm-c")].map((x) => Number(x.style.getPropertyValue("--p")));
  const [gov, mon] = [p(rows[0]), p(rows[1])];
  expect(gov[0]).toBeLessThan(mon[0]);     // 10 条 < 20 条：越多越深
  expect(gov[2]).toBe(gov[1]);             // 同为 5 条深浅相同
  expect(gov[3]).toBe(0);                  // 0 条不着色
  expect(mon[1]).toBeGreaterThan(gov[1]);  // 10 条 > 5 条
  expect(c.textContent).not.toMatch(/测评结论|认证结论|符合等保|通过认证/);
  for (const w of FORBIDDEN_WORDS) expect(c.textContent).not.toContain(w);
});

test("AC-health-08：改产品 / 行业 / 地域筛选写进地址、取数随筛选变；默认组合的下拉标“默认”", async () => {
  roles = ["knowledge_admin"];
  const ov = vi.fn(() => Promise.resolve({ rules_version: "r2", updated_at: "每日 06:00",
    filters: { industries: ["银行", "电力"], regions: ["中国大陆"], products: ["SOC", "IRE"], default: { product: "SOC", industry: "银行", region: "中国大陆" } },
    applied: { industry: "银行", region: "中国大陆", product: "全部" },
    combo: { product: "SOC", industry: "银行", region: "中国大陆", is_default: true },
    writable_rate: 62, writable_rate_all: 54, defined_rate: 74, banners: [],
    trend: { points: [], eta: null, target: 70 }, domains: [{ key: "GOV", name: "治理与战略" }],
    cells: [{ product: "SOC", rate: 75, domains: { GOV: { writable: 1 } }, domain_rates: { GOV: 100 } }] }));
  Object.assign(stub, { kbHealthOverview: ov });
  const c = await render(<><KbHealth /><Where /></>, "/kb/health");
  await tick();
  // issue 2617（v10.2 页头）：筛选并进页头组合芯片，点芯片展开三个下拉
  await act(async () => { c.querySelector('[aria-label="组合"] .u-chip').click(); });
  const opt = (label) => [...c.querySelectorAll(`select[aria-label="${label}"] option`)].map((o) => o.textContent);
  expect(opt("行业")[0]).toBe("默认 · 银行");
  expect(opt("地域")[0]).toBe("默认 · 中国大陆");
  for (const [label, val, key] of [["行业", "电力", "industry"], ["产品", "IRE", "product"]]) {
    await act(async () => {
      const s = c.querySelector(`select[aria-label="${label}"]`);
      s.value = val; s.dispatchEvent(new Event("change", { bubbles: true }));
    });
    await tick();
    expect(c.querySelector('[aria-label="当前地址"]').textContent).toContain(`${key}=${val}`);
  }
  expect(ov).toHaveBeenLastCalledWith({ industry: "电力", product: "IRE" });
});

test("AC-fresh-01：“到期”环标题与说明同数——自动续期 21 · 待复核 2；程序规则 N · Agent 判 N", async () => {
  roles = ["knowledge_admin"];
  stub.kbOpsMetrics = () => Promise.resolve({ published: 1, published_30d: 0, in_review: 0, drafts: 0, review_due: 0, review_due_30d: 0, retired: 0,
    searches_30d: 0, zero_hit_searches_30d: 0, by_source: {}, renew: { days: 30, handled: 23, renewed: 21, flagged: 2, by_rule: 15, by_agent: 6, pending: 1 } });
  stub.kbHealthOverview = () => Promise.resolve({});
  const c = await render(<KbOpsMetrics />);
  await tick();
  const r = c.querySelector('[aria-label="到期复核"]');
  expect(r.querySelector("h2").textContent).toBe("到期：自动续期 21 · 待复核 2");
  expect(r.textContent).toContain("近 30 天到期 23 条");
  expect(r.textContent).toContain("无异常自动续期 21");
  expect(r.textContent).toContain("程序规则 15 · Agent 判 6");
  expect(r.textContent).toContain("有异常出复核卡 2");
});

test("AC-kprod-06：黄金样例单列一栏“只作参照，与模板分开”，不在页签表里", async () => {
  stub.kbProduct = () => Promise.resolve({ code: "SOC", name: "SOC 运营体系设计", view_kind: "能力",
    coverage: { rate: 76, covered: 19, total: 25 }, baseline: { version: "v0", expert_review: "pending", pack: { version: "v1", date: "2026-12-15" } }, in_use: 1,
    tabs: { scope: [{ domain: "GOV", control: "SOC.ORG.01", name: "运营组织", checkpoints: 6, required: true, layer: "产品基线" }],
      roles: [], questions: [], observe: [], docs: [], outputs: [] },
    samples: [{ key: "R1", title: "示例报告 · BANK-A（虚拟）" }] });
  stub.kbPanorama = () => Promise.resolve({ options: { products: [{ code: "SOC", name: "SOC 运营体系设计" }] } });
  stub.myTasks = () => Promise.resolve({ tasks: [] });
  const c = await render(<KbPanorama />, "/kb/panorama?view=product&product=SOC&page=product");
  await tick();
  const box = c.querySelector("[aria-label='黄金样例']");
  expect(box.textContent).toContain("只作参照，与模板分开");
  expect(box.textContent).toContain("示例报告 · BANK-A（虚拟）");
  expect(box.closest("table")).toBeNull();
  expect([...c.querySelectorAll("table")].filter((x) => !box.contains(x)).some((x) => x.textContent.includes("示例报告"))).toBe(false);   // 页签表里没有样例
});
