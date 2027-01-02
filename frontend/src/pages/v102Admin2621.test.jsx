// issue 2621（v10.2 普查 · 知识中心以外的前端差异）：左栏原因码、个人设置、审计日志、平台管理、指标看板。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const fns = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => fns[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", displayName: "林舟", roles: ["consultant", "project_lead"],
    prefs: { notify_mode: "urgent", notify_digest: true, home_page: "my-tasks",
      home_options: [{ key: "my-tasks", label: "我的任务" }, { key: "projects", label: "我的项目" }] } },
  savePrefs: vi.fn(async () => {}), refresh: vi.fn(async () => {}) }),
}));

const { reasonOf, healthLine } = await import("../healthNames.js");
const { default: Settings, versionText } = await import("./Settings.jsx");
const { default: Audit, ChainLine } = await import("./Audit.jsx");
const { default: AdminStatus } = await import("./AdminStatus.jsx");
const { redLinesV102, DeliveryCard } = await import("./Indicators.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await act(async () => {});
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; for (const k of Object.keys(fns)) delete fns[k]; });

test("左栏：后端原因码 auth_rejected / not_enabled / other 都有中文名，后端下发的 reason_labels 优先", () => {
  const h = { status: "degraded", checks: { rerank: "down: HTTP 401", embedding: "down: x", llm: "down: y" },
    reasons: { rerank: "auth_rejected", embedding: "not_enabled", llm: "other" } };
  expect(reasonOf(h, "rerank")).toBe("密钥被拒");
  expect(reasonOf(h, "embedding")).toBe("未启用");
  expect(reasonOf(h, "llm")).toBe("其他");
  expect(reasonOf({ ...h, reason_labels: { auth_rejected: "口令被拒" } }, "rerank")).toBe("口令被拒");
  expect(healthLine({ status: "degraded", checks: { rerank: "down: HTTP 401" }, reasons: { rerank: "auth_rejected" } }))
    .toBe("重排服务异常·密钥被拒");
});

test("个人设置按 v10.2 me：账户区 › 个人设置、本人可改；姓名、角色、修改口令按钮、默认首页分段、版本", async () => {
  fns.version = async () => ({ sha: "abcdef1234567", built_at: "" });
  const c = await render(<Settings />);
  expect(c.querySelector(".cap").textContent).toBe("账户区 · 本人可改");
  expect(c.querySelector("h1").textContent).toBe("个人设置");
  const dts = [...c.querySelectorAll('[aria-label="个人信息"] dt')].map((d) => d.textContent);
  expect(dts).toEqual(["姓名", "角色", "口令", "默认首页", "通知", "界面密度", "版本"]);
  expect(c.textContent).toContain("林舟");
  expect(c.textContent).toContain("顾问、业务负责人");
  expect([...c.querySelectorAll("button")].some((b) => b.textContent === "修改口令")).toBe(true);
  expect(c.querySelector('.u-seg[aria-label="默认首页"]')).not.toBeNull();
  expect(c.querySelector("select")).toBeNull();
  expect(c.textContent).toContain("后端 abcdef1");
}, 30000);

test("个人设置：版本取 /api/version（issue 2628 去掉“待后端补字段”，取不到写“—”）", () => {
  expect(versionText(null)).toMatch(/^前端 .+ · 后端 —$/);
  expect(versionText({ sha: "dev" })).toMatch(/ · 后端 dev$/);
});

test("审计日志按 v10.2 auditlog：页头导出与“删除记录”，下一行校验状态；“共 N 条”取后端 total（issue 2628）", async () => {
  fns.auditMeta = async () => ({ prefixes: [], results: [], names: {}, detail_keys: {} });
  fns.auditStatus = async () => ({ auto: { at: "2027-01-08T03:00:00Z", ok: true, checked: 12 }, alert: null, total: 42, last: { at: "2027-01-08T03:00:00Z", ok: true } });
  fns.audit = async () => [];
  fns.auditCount = async () => ({ total: 0 });
  fns.auditHeads = async () => [];
  const c = await render(<Audit />);
  const head = c.querySelector(".sb");
  expect([...head.querySelectorAll("button")].map((b) => b.textContent)).toContain("导出");
  expect(head.querySelector('a[href="/audit/deletion-records"]').textContent).toContain("删除记录");
  const line = c.querySelector('[aria-label="校验状态"]');
  expect(line.textContent).toContain("哈希链校验通过");
  expect(line.textContent).toContain("共 42 条");
  expect(line.textContent).not.toContain("待后端");
  expect(c.querySelector('details[aria-label="哈希链校验"]').open).toBe(false);
  expect(c.querySelector('details[aria-label="更多筛选"]')).not.toBeNull();
}, 30000);

test("审计校验状态行：后端给 total 时写“共 N 条”", async () => {
  const c = await render(<ChainLine status={{ auto: { at: "2027-01-08T03:00:00Z", ok: true }, alert: null, total: 1208334 }} />);
  expect(c.textContent).toContain("共 1,208,334 条");
}, 30000);

test("审计校验状态行：最近校验取后端 last（自动或人工，不限 7 天），没有自动校验时也显示时间（issue 2628）", async () => {
  const c = await render(<ChainLine status={{ auto: null, alert: null, total: 3, last: { at: "2026-12-20T03:00:00Z", ok: true } }} />);
  expect(c.textContent).toContain("共 3 条");
  expect(c.textContent).not.toMatch(/最近校验 —/);
  expect(c.textContent).not.toContain("待后端");
}, 30000);

test("平台管理：组件状况、告警、排队与任务、存储与备份折进“运行明细”，全部正常时默认收起、有异常时展开", async () => {
  fns.health = async () => ({ status: "ok", checks: { database: "ok" } });
  let c = await render(<AdminStatus />);
  expect(c.querySelector(".cap").textContent).toBe("系统 · 系统管理员");
  let d = c.querySelector('details[aria-label="运行明细"]');
  expect(d.open).toBe(false);
  expect(d.querySelector('table[aria-label="组件状况"]')).not.toBeNull();
  act(() => root.unmount()); el.remove();
  fns.health = async () => ({ status: "degraded", checks: { database: "down: x" } });
  c = await render(<AdminStatus />);
  d = c.querySelector('details[aria-label="运行明细"]');
  expect(d.open).toBe(true);
}, 30000);

test("指标三条红线按 v10.2 口径；后端没给 red_lines 时写“待后端补字段”", () => {
  expect(redLinesV102(null).map((l) => [l.title, l.tone, l.sub])).toEqual([
    ["客户数据不出项目区", "na", "待后端补字段"], ["模型只经网关", "na", "待后端补字段"], ["资质边界", "na", "待后端补字段"]]);
  const r = redLinesV102({ unauthorized: 0, not_found_blocked: 3, gateway_bypass: 1, forbidden_terms: 0 });
  expect(r.map((l) => [l.tone, l.sub])).toEqual([["ok", "越权访问 0 · 404 拦截 3"], ["bad", "旁路调用 1"], ["ok", "禁用结论用语命中 0"]]);
});

test("指标“交付”块：关口按期率、一次签回率、回流按时率三条横条；没数据写“待后端补字段”", async () => {
  let c = await render(<DeliveryCard d={null} />);
  expect(c.textContent).toContain("待后端补字段");
  act(() => root.unmount()); el.remove();
  c = await render(<DeliveryCard d={{ gate_on_time: 92, first_sign_back: 78, reflow_on_time: 88 }} />);
  expect(c.textContent).toContain("关口按期率");
  expect(c.textContent).toContain("92%");
  expect(c.querySelectorAll("g[data-k]").length).toBe(3);
  expect(c.innerHTML).not.toMatch(/#[0-9a-fA-F]{3,6}\b/);
}, 30000);
