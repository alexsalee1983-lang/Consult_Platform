// 六期 #2037（v10 对齐第 4 步 · 管理规则组，核对表第 37～45 页）：按 e2e/v10-diff.spec.js 的抽取口径
// （h1、h2～h4、u-seg、表头、svg[role=img] 图表、按钮）断言 A 类条目已补。接口打桩，只用虚拟客户。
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
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "lead1", roles } }) }));
const { default: SettingsRules } = await import("./SettingsRules.jsx");
const { default: AdminStatus } = await import("./AdminStatus.jsx");
const { default: Indicators } = await import("./Indicators.jsx");
const { default: QualityIncidents, focusIncident } = await import("./QualityIncidents.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; for (const k in stub) delete stub[k]; roles = ["knowledge_admin"]; });

const h3 = (c) => [...c.querySelectorAll("h2,h3,h4")].map((h) => h.textContent);
const heads = (c) => [...c.querySelectorAll("table")].map((t) => [...t.querySelectorAll("th")].map((x) => x.textContent).join("|"));
const charts = (c) => c.querySelectorAll("svg.ch,svg[role=img]").length;
const btns = (c) => [...c.querySelectorAll("button,a[href]")].map((b) => b.textContent);
const link = (c, text) => [...c.querySelectorAll("a[href]")].find((a) => a.textContent === text)?.getAttribute("href");

const VIEW = {
  version: "r7", file_version: "r1", mode: "propose", can_propose: true, can_approve: false, can_set_default: false,
  writable_default: {}, items: [{ key: "a.b", label: "“勉强”下限", value: 0.5, default: 0.5, since: "" }],
  pending: [{ id: 3, requested_by: "kadmin", reason: "12 月试写校准", items: [{ key: "a.b", label: "“勉强”下限", value: 0.55, old_value: 0.5 }] }],
  history: [{ id: 2, status: "applied", ruleset: "r7", rollback_to: null, reason: "x", requested_by: "kadmin", decided_by: "lead2", items: [] }],
};
const PRODUCTS = [{ code: "DSM", name: "数据安全管理体系咨询", version: "v1", ready: true, modules: [], deliverables: [],
  facts: [{ key: "scope", name: "范围", count: 7, fields: [] }, { key: "risk", name: "约束", count: 5, fields: [] }], facts_total: 12,
  baselines: [{ kind: "问卷", version: "v3.2", flow: "知识管理员审 → 业务负责人批", items: 40 },
    { kind: "资料清单", version: "v2.4", flow: "知识管理员审 → 业务负责人批", items: 20, required: 8, candidate: "BANK-A 改动 2 处 · 审核中" }] }];
const CANDS = [
  { id: 5, label: "v2026.5", stage: "candidate", origin_name: "项目里改过", project_count: 3, note: "访谈提纲题改写", needs_expert: false },
  { id: 4, label: "v2026.4", stage: "reviewed", origin_name: "依据变了", project_count: 0, note: "页边距", needs_expert: true, expert_by: "" },
];
const PACKS = [{ product: "SOC", name: "SOC 运营体系设计 · 模板包", files: [{ key: "r", level: "签" }, { key: "q", level: "审" }, { key: "i", level: "看" }],
  current: { version: "v1", label: "v1 首版", state: "active" }, versions: [{ version: "v1", label: "v1 首版", date: "2026-12-15", source: "统筹首稿 · 通用模型补" }] }];
function rulesStubs() {
  stub.settingsRules = vi.fn(async () => VIEW);
  stub.catalogProducts = vi.fn(async () => PRODUCTS);
  stub.companyTemplateCandidates = vi.fn(async () => ({ mode: "maintain", candidates: CANDS }));
  stub.templatePacks = vi.fn(async () => ({ packs: PACKS }));
  stub.companyTemplates = vi.fn(async () => ({ mode: "maintain", storage: true, versions: [], locks: ["资质边界页脚"] }));
  stub.companyTemplateKinds = vi.fn(async () => ({ kinds: [{ kind: "notice", name: "授权与告知书", note: "", sections: [{ key: "a", text: "致客户", locked: true }],
    variables: [{ name: "客户名", source: "项目全景 · 客户概况", required: true, example: "BANK-A" }] }] }));
}

test("A-37：产品与模块配置——全景字段清单与产品基线两块、候选列、热力图、去版本与审批", async () => {
  rulesStubs();
  const c = await render(<SettingsRules />, "/settings/rules?tab=prod");
  expect(h3(c)).toEqual(expect.arrayContaining(["全景字段清单 · 产品 × 9 维度", "产品基线"]));
  expect(heads(c)).toContain("基线|产品|版本|候选|流程");   // issue 2621：v10.2 基线表五列，条目数挪到版本格提示
  expect(c.textContent).toContain("BANK-A 改动 2 处 · 审核中");
  expect(charts(c)).toBeGreaterThanOrEqual(1);
  expect(link(c, "版本与审批")).toBe("/settings/rules?tab=ver");
});

test("A-38：交付规则——默认签署链图、表头 项|值|说明", async () => {
  rulesStubs();
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, items: [...VIEW.items, { key: "delivery.chase_interval_days", label: "回收催办", group: "delivery", value: 5, default: 5 }] }));
  const c = await render(<SettingsRules />, "/settings/rules?tab=dlv");
  expect(heads(c)).toContain("项|值|说明|改为");
  expect(c.querySelector('svg[aria-label="默认签署链"]')).toBeTruthy();
  expect(c.textContent).toContain("默认签署链");
});

test("A-39：知识规则——自动发布护栏图（缺字段时写明待后端）与 项|值 表", async () => {
  rulesStubs();
  let c = await render(<SettingsRules />, "/settings/rules?tab=kb");
  expect(h3(c)).toContain("自动发布护栏 · 最近 20 个样本");
  expect(heads(c)).toContain("项|值");
  expect(c.textContent).toContain("统计抽样");
  expect(charts(c)).toBeGreaterThanOrEqual(1);
  expect(c.textContent).toContain("还没有抽检样本");
  expect(c.textContent).not.toContain("待后端");
  act(() => root.unmount()); el.remove();
  stub.settingsRules = vi.fn(async () => ({ ...VIEW, guard_samples: [{ batch: "B-0107", fail_pct: 4 }, { batch: "B-0108", fail_pct: 12 }] }));
  c = await render(<SettingsRules />, "/settings/rules?tab=kb");
  expect(c.textContent).toContain("1 个样本超过暂停线");
});

test("A-40：版本与审批——四块、三张表头、审批链与按钮", async () => {
  rulesStubs();
  const c = await render(<SettingsRules />, "/settings/rules?tab=ver");
  expect(h3(c)).toEqual(expect.arrayContaining(["规则集版本", "模板与产品基线 · 新版候选", "待审批", "产品模板包 · 版本记录"]));
  const hs = heads(c);
  expect(hs).toContain("候选|触发|涉及项目|差异|状态|");
  expect(hs).toContain("提议|项|旧值|新值|理由|提议人");
  expect(hs).toContain("模板包|版本|日期|来源|状态|");
  expect(c.textContent).toContain("r8");   // 下一版号
  const b = btns(c);
  for (const t of ["生成候选 2", "知识管理员审 1", "版式变更：专家认可 1", "业务负责人批 0", "生效 v(n+1) 0", "看差异", "审", "预览", "新建提议"]) expect(b).toContain(t);
  expect(charts(c)).toBeGreaterThanOrEqual(1);
});

test("A-41：公司模板——标题公司模板库、四块、本项目取值、两张表、两张图、按钮", async () => {
  rulesStubs();
  const c = await render(<SettingsRules />, "/settings/rules?tab=tpl");
  expect(c.querySelector("h1").textContent).toBe("公司模板库");
  expect(h3(c)).toEqual(expect.arrayContaining(["授权与告知书", "模板库清单 v1 · 41 项", "产品模板包", "新版候选 · 4 种触发"]));
  const hs = heads(c);
  expect(hs).toContain("变量|本项目取值|来源|必填");
  expect(hs).toContain("段|模板|签|审|看|免|合计");
  expect(hs).toContain("产品|文件|签 · 审 · 看|示例项目|版本|");
  expect(charts(c)).toBeGreaterThanOrEqual(2);
  const b = btns(c);
  for (const t of ["资料清单基线候选 1", "问卷基线生效", "提交修订（走审批）", "预览", "→ 去 版本与审批"]) expect(b).toContain(t);
  expect(link(c, "→ 去 版本与审批")).toBe("/settings/rules?tab=ver");
});

test("A-42：平台管理——标题平台管理，运行状况有接口 p95 图", async () => {
  stub.health = vi.fn(async () => ({ status: "ok", checks: {} }));
  stub.adminStatusTrend = vi.fn(async () => ({ days: ["12-22"], queue: { waiting: 0, alert: 10 }, llm_calls: [1], guard_blocks: [0], job_failed: [0],
    api_p95: [{ hour: "05:00", ms: 300 }, { hour: "06:00", ms: 1800 }], p95_alert_ms: 1500 }));
  const c = await render(<AdminStatus />);
  expect(c.querySelector("h1").textContent).toBe("平台管理");
  expect(h3(c)).toContain("接口 p95 · 近 24 小时");
  expect(c.querySelector('svg[aria-label="接口 p95 近 24 小时"]')).toBeTruthy();
  expect(c.textContent).toContain("06:00 超阈值");
});

test("工作项 2449：接口 p95 图两条折线（全部接口 + 我的任务）与图例", async () => {
  stub.health = vi.fn(async () => ({ status: "ok", checks: {} }));
  stub.adminStatusTrend = vi.fn(async () => ({ days: ["12-22"], queue: { waiting: 0, alert: 10 }, llm_calls: [1], guard_blocks: [0], job_failed: [0],
    api_p95: [{ hour: "05:00", ms: 300 }, { hour: "06:00", ms: 2300 }],
    api_p95_tasks: [{ hour: "05:00", ms: 120 }, { hour: "06:00", ms: 150 }], p95_alert_ms: 2000 }));
  const c = await render(<AdminStatus />);
  const svg = c.querySelector('svg[aria-label="接口 p95 近 24 小时"]');
  expect(svg.querySelectorAll("polyline").length).toBe(2);
  expect(c.querySelector(".chart-legend").textContent).toContain("全部接口 p95");
  expect(c.querySelector(".chart-legend").textContent).toContain("我的任务 p95");
  expect(c.textContent).toContain("06:00 超阈值");
});

test("A-44：指标看板——7/30/90 天 u-seg、三条红线与质量事件两块、质量事件链接", async () => {
  roles = ["project_lead"];
  stub.indicators = vi.fn(async () => ({ metrics: [], series: [] }));
  stub.qualityIncidents = vi.fn(async () => ({ items: [{ id: 1, level: "P2", status: "graded" }] }));
  const c = await render(<Indicators />);
  expect([...c.querySelectorAll(".u-seg button")].map((b) => b.textContent)).toEqual(["7 天", "30 天", "90 天"]);
  expect(h3(c)).toEqual(expect.arrayContaining(["三条红线", "质量事件"]));
  expect(link(c, "→ 质量事件")).toBe("/quality-incidents");
});

const INC = [
  { id: 2, no: "QE-0105", level: "P2", status: "correct", category: "fact_mismatch", category_label: "差距报告引用了已废止条款", created_at: "2026-12-20T00:00:00Z", events: [] },
  { id: 3, no: "QE-0106", level: "P3", status: "graded", category_label: "措辞", created_at: "2026-12-19T00:00:00Z", events: [] },
];

test("A-45：质量事件——根因与当前事件两块、两张图、确认根因；投毒处置 5 步", async () => {
  roles = ["project_lead"];
  expect(focusIncident(INC).id).toBe(2);   // P2 先于 P3
  stub.qualityIncidents = vi.fn(async () => ({ items: INC, summary: { open: 2, by_level: {}, overdue: 0 } }));
  stub.kbPoisonList = vi.fn(async () => []);
  let c = await render(<QualityIncidents />, "/quality-incidents");
  expect(h3(c)).toEqual(expect.arrayContaining(["根因", "QE-0105 · P2 · 差距报告引用了已废止条款"]));
  expect(charts(c)).toBeGreaterThanOrEqual(2);
  expect(btns(c)).toContain("确认根因");
  expect(c.querySelector(".ch-pair.c-1-2 [aria-label='近 90 天根因'] ~ [aria-label='当前事件']")).toBeTruthy();   // issue 2617：根因 | 当前事件
  expect(c.querySelector("h1").textContent).toBe("质量事件");
  expect([...c.querySelectorAll("[data-level]")].map((x) => x.textContent)).toEqual(["P1 0 · 无倒计时", "P2 1", "P3 1"]);
  act(() => root.unmount()); el.remove();
  c = await render(<QualityIncidents />, "/quality-incidents?tab=poison");
  expect(h3(c)).toContain("投毒处置 · 5 步");
  expect(c.querySelector('svg[aria-label="投毒处置五步"]')).toBeTruthy();
});
