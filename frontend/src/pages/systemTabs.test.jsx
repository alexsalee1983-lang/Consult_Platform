// 六期 A142（#952 第一节 4）：知识运营 / 平台管理各四页签；取消“运行与审计”中转页，/system 按角色跳转。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let roles = ["knowledge_admin"];
let stats = null;
let health = null;
let overview = null;
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => () => (k === "kbOpsMetrics" && stats ? Promise.resolve(stats)
    : k === "health" && health ? Promise.resolve(health)
    : k === "kbHealthOverview" && overview ? Promise.resolve(overview) : new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles } }),
}));

const { ADMIN_TABS, AUDIT_TABS, KB_OPS_TABS, systemHome, systemPagesFor, tabsFor } = await import("../systemTabs.js");
const { default: SysTabs } = await import("../components/SysTabs.jsx");
const { default: SystemHub } = await import("./SystemHub.jsx");
const { default: KbOpsMetrics } = await import("./KbOpsMetrics.jsx");
const { default: AdminStatus } = await import("./AdminStatus.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; roles = ["knowledge_admin"]; stats = health = overview = null; });
const labels = (tabs, r) => tabsFor(tabs, { roles: r }).map((t) => t.label);
const BANNED = /近期可写率|商机|⛔|够写|有短板|把握不大|够不够|运行与审计/;

test("知识运营四页签：知识管理员看全四个，专家只有来源与采集、报告疑似投毒", () => {
  expect(labels(KB_OPS_TABS, ["knowledge_admin"])).toEqual(["入库批次", "来源与采集", "下发包", "投毒处置", "运营指标"]);
  expect(labels(KB_OPS_TABS, ["knowledge_expert"])).toEqual(["来源与采集", "下发包", "报告疑似投毒"]);
  expect(labels(KB_OPS_TABS, ["consultant"])).toEqual([]);
});

test("平台管理四页签只给系统管理员（工作项 1236 模板文件与备份并入运行状况）", () => {
  expect(labels(ADMIN_TABS, ["sys_admin"])).toEqual(["用户与权限", "模型与网关", "运行配置", "运行状况"]);
  expect(labels(ADMIN_TABS, ["knowledge_admin", "project_lead", "security_auditor"])).toEqual([]);
});

test("D38（议题 1152）：审计日志两页签（审计日志 / 删除记录）只给安全审计员", async () => {
  expect(labels(AUDIT_TABS, ["security_auditor"])).toEqual(["审计日志", "删除记录"]);
  expect(labels(AUDIT_TABS, ["sys_admin", "project_lead", "knowledge_admin"])).toEqual([]);
  roles = ["security_auditor"];
  const c = await render(<SysTabs tabs={AUDIT_TABS} label="审计日志"><p>删除记录页</p></SysTabs>, "/audit/deletion-records");
  const tabs = [...c.querySelectorAll('nav[aria-label="审计日志页签"] a')];
  expect(tabs.map((a) => a.getAttribute("href"))).toEqual(["/audit", "/audit/deletion-records"]);
  expect(c.querySelector("a.on").textContent).toBe("删除记录");
});

test("系统块按角色直达，不再有运行与审计中转", () => {
  const sys = (r) => systemPagesFor({ roles: r }).map((p) => p.label);
  expect(sys(["consultant", "project_lead"])).toEqual(["指标看板", "质量事件"]);
  expect(sys(["knowledge_admin"])).toEqual(["知识运营"]);
  expect(sys(["security_auditor"])).toEqual(["审计日志", "资料删除（只读）"]);   // A166；#1152 D38 删除记录改为审计日志页签
  expect(sys(["sys_admin"])).toEqual(["平台管理"]);
  expect(sys(["consultant"])).toEqual([]);
  expect(systemHome({ roles: ["knowledge_admin"] })).toBe("/kb/batches");
  expect(systemHome({ roles: ["sys_admin"] })).toBe("/admin/users");
  expect(systemHome({ roles: ["security_auditor"] })).toBe("/audit");
  expect(systemHome({ roles: ["consultant"] })).toBe("/");
});

function Where() { return <div data-testid="at">{useLocation().pathname}</div>; }

test("旧地址 /system 跳到该角色系统块第一页", async () => {
  for (const [r, to] of [[["sys_admin"], "/admin/users"], [["knowledge_admin"], "/kb/batches"], [["consultant", "project_lead"], "/indicators"]]) {
    roles = r;
    const c = await render(<Routes><Route path="/system" element={<SystemHub />} /><Route path="*" element={<Where />} /></Routes>, "/system");
    expect(c.querySelector("[data-testid=at]").textContent).toBe(to);
    act(() => root.unmount()); el.remove(); root = el = null;
  }
});

test("页签条：当前页高亮，只有一个页签时不出页签条", async () => {
  let c = await render(<SysTabs tabs={KB_OPS_TABS} label="知识运营"><p>批次页</p></SysTabs>, "/kb/batches");
  const tabs = [...c.querySelectorAll('nav[aria-label="知识运营页签"] a')];
  expect(tabs.map((a) => a.getAttribute("href"))).toEqual(["/kb/batches", "/kb/sources", "/kb/sources#packs", "/kb/poison", "/kb/ops/metrics"]);
  expect(c.querySelector("a.on").textContent).toBe("入库批次");
  expect(c.textContent).toContain("批次页");
  act(() => root.unmount()); el.remove();
  roles = ["consultant", "project_lead"];
  c = await render(<SysTabs tabs={KB_OPS_TABS} label="知识运营"><p>投毒页</p></SysTabs>, "/kb/poison");
  expect(c.querySelector("nav")).toBeNull();
  expect(c.textContent).toContain("投毒页");
});

test("issue 2617：下发包页签（/kb/sources#packs）与来源与采集按锚点分开点亮", async () => {
  roles = ["knowledge_admin"];
  let c = await render(<SysTabs tabs={KB_OPS_TABS} label="知识运营"><p /></SysTabs>, "/kb/sources");
  expect([...c.querySelectorAll("a.on")].map((a) => a.textContent)).toEqual(["来源与采集"]);
  act(() => root.unmount()); el.remove();
  c = await render(<SysTabs tabs={KB_OPS_TABS} label="知识运营"><p /></SysTabs>, "/kb/sources#packs");
  expect([...c.querySelectorAll("a.on")].map((a) => a.textContent)).toEqual(["下发包"]);
});

test("运营指标（issue 2617 按 v10.2）：只留四张质量 KPI 与到期面板，旧运营计数四格与来源构成删掉；护栏抽检暂无数据时写明何时有数", async () => {
  stats = { published: 120, published_30d: 18, in_review: 4, drafts: 7, review_due: 2, review_due_30d: 5, retired: 3,
    searches_30d: 200, zero_hit_searches_30d: 10, by_source: { public: 90, expert: 30 } };
  let c = await render(<KbOpsMetrics />);
  const t = c.textContent;
  expect(c.querySelector('[aria-label="运营指标"]')).toBeNull();
  expect(c.querySelector('[aria-label="来源构成"]')).toBeNull();
  expect(c.querySelector("h1")).toBeNull();
  expect(t).not.toContain("零命中检索");
  expect(c.querySelector('[aria-label="护栏抽检"]').textContent).toContain("暂无数据");
  expect(BANNED.test(t)).toBe(false);
  act(() => root.unmount()); el.remove();
  stats = { ...stats, guard_spot: { checked: 40, failed: 2 } };
  c = await render(<KbOpsMetrics />);
  expect(c.querySelector('[aria-label="护栏抽检"]').textContent).toContain("5%");
});

test("工作项1188 D27：运营指标补齐依据层可用率、需求已定义率、专家一致率、到期续期（与健康总览同口径）", async () => {
  stats = { published: 120, published_30d: 18, in_review: 4, drafts: 7, review_due: 2, review_due_30d: 5, retired: 3,
    searches_30d: 200, zero_hit_searches_30d: 10, by_source: { public: 90 },
    renew: { days: 30, handled: 23, renewed: 21, flagged: 2, by_rule: 15, by_agent: 6, pending: 1 } };
  overview = { basis_rate: 91, defined_rate: 88, trend_v33: { points: [
    { products: { SOC: { basis_rate: 86, defined_rate: 70 }, IRE: { basis_rate: 88, defined_rate: 76 } } },
    { products: { SOC: { basis_rate: 90, defined_rate: 86 }, IRE: { basis_rate: null, defined_rate: 90 } } }] } };
  const c = await render(<KbOpsMetrics />);
  const q = c.querySelector('[aria-label="质量指标"]').textContent;
  expect(q).toContain("依据层可用率91%");
  expect(q).toContain("需求已定义率88%");
  expect(q).toContain("专家一致率（近 30 天）—");   // #2456 B：无抽检样本不编数字
  expect(q).toContain("暂无数据：依据层家族 Agent 抽检");
  expect(c.querySelectorAll('[aria-label="质量指标"] svg.spark').length).toBe(2);
  const r = c.querySelector('[aria-label="到期复核"]').textContent;
  expect(c.querySelector('[aria-label="到期复核"] [data-ch="hbar"]')).toBeTruthy();   // issue 2617：横向条（演示 hbar），不再是环
  expect(r).toContain("已到期待处理1");
  expect(r).toContain("30 天内到期5");
  expect(r).toContain("已续期（近 30 天）21");
  expect(r).toContain("到期 23 条");
  expect(r).toContain("出复核卡 2");
  expect(BANNED.test(c.textContent)).toBe(false);
});

test("AC-fresh-01 / 总成 6.7 走查 T4：运营指标标题改“到期：自动续期 N · 待复核 N”，取代“到期续期”", async () => {
  stats = { published: 1, by_source: {}, renew: { days: 30, handled: 23, renewed: 21, flagged: 2, by_rule: 15, by_agent: 6, pending: 1 } };
  overview = {};
  const c = await render(<KbOpsMetrics />);
  const sec = c.querySelector('[aria-label="到期复核"]');
  expect(sec.querySelector("h2").textContent).toBe("到期：自动续期 21 · 待复核 2");
  expect(sec.textContent).not.toContain("到期续期");
  expect(sec.textContent).toContain("待复核");
});

test("D27 走势：快照各产品均值，缺数的产品不计", async () => {
  const { trendOf } = await import("./KbOpsMetrics.jsx");
  const ov = { trend_v33: { points: [{ products: { A: { basis_rate: 80 }, B: { basis_rate: 90 } } },
    { products: { A: { basis_rate: null } } }, { products: { A: { basis_rate: 70 }, B: { basis_rate: null } } }] } };
  expect(trendOf(ov, "basis_rate")).toEqual([85, 70]);
  expect(trendOf(null, "basis_rate")).toEqual([]);
});

test("运行状况：逐个组件列状态", async () => {
  roles = ["sys_admin"];
  health = { status: "down", checks: { database: "ok", llm: "demo", redis: "down: refused" } };
  const c = await render(<AdminStatus />);
  const rows = [...c.querySelectorAll("tbody tr")].map((r) => r.textContent);
  expect(rows).toEqual(["数据库正常", "大模型演示模式", "缓存异常·连不上"]);   // issue 2563（v10.2 2.13 第 3 条）：异常带原因类别
  expect(BANNED.test(c.textContent)).toBe(false);
});
