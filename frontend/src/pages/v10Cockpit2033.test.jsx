// issue 2033（六期 v10 对齐第 4 步）：驾驶舱六页 A 类差异转前端测试——标题、区块（h2～h4）、表头、图表、按钮与去向
// 按 docs/v10对齐核对-2026-12-22.md 第 5～10 页逐条断言。接口一律打桩，只用虚拟客户（BANK-A、GRID-B）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "u1", roles: ["consultant"] } }) }));
const { DeliveryManagePage } = await import("./Delivery.jsx");
const { default: DeliveryBrief } = await import("../components/DeliveryBrief.jsx");
const { StrictPage } = await import("./StrictPage.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  for (let i = 0; i < 3; i++) await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const heads = (c) => [...c.querySelectorAll("h1,h2,h3,h4")].map((h) => h.textContent);
const ths = (c) => [...c.querySelectorAll("th")].map((x) => x.textContent);
const acts = (c) => [...c.querySelectorAll("button,a[href]")].map((x) => [x.textContent.replace(/^→\s*/, "").trim(), x.getAttribute("href") || ""]);
const has = (c, t, href) => acts(c).some(([x, h]) => x.includes(t) && (href == null || h.startsWith(href)));
const charts = (c) => c.querySelectorAll("svg[role=img]").length;

const PROJECT = { code: "BANK-A", service: "数据安全管理体系咨询", industry: "银行", tier: "standard", phase: 2, phase_name: "分析", depth: "standard",
  deliverables: [{ code: "D3", title: "事实清单", status: "review" }, { code: "D4", title: "差距分析报告", status: "drafting" },
    { code: "D5", title: "目标方案", status: "not_started" }, { code: "D8", title: "结项报告", status: "not_started" }], confirmations: [] };
const PM = {
  plan: { start: "2026-11-16", today: "2027-01-08", week: 8, phase: "分析", source: "启动会回流",
    milestones: [{ stage: "中期", what: "中期会", planned: "2027-01-14", predicted: "2027-01-14", status: "ok" }], finish: { planned: "2027-03-12", predicted: "2027-03-12" } },
  issues: { items: [], counts: {} }, change_orders: { items: [], counts: {}, note: "" },
  chase: { contact: "张工（虚拟）", items: [{ kind: "资料", what: "R-60 数据处理活动清单", overdue: true, late_days: 4 }], counts: {} },
  summary: { late: false, finish: { planned: "2027-03-12", predicted: "2027-03-12" }, issues: 0, risks: 0, change_candidates: 0, chase_overdue: 1, chase_total: 1 },
};
const LIGHTS = ["进度", "质量", "客户", "知识", "团队"].map((axis, i) => ({ axis, light: i === 2 ? "y" : "ok", score: 80, why: "", link: "plan" }));
const GATES = { gates: [{ id: "1", name: "关口 ①", title: "确认单与授权书签回", after: "启动会后", status: "passed", status_name: "已放行", payments: [] },
  { id: "2", name: "关口 ②", title: "差距分析报告客户确认", after: "中期汇报会后", status: "open", status_name: "未放行", payments: [] }], unmapped: [] };
const base = () => {
  stub.project = async () => PROJECT;
  stub.pm = async () => PM;
  stub.outputs = async () => ({ stages: [], closeout: [] });
  stub.gateSigns = async () => ({ gates: [] });
  stub.members = async () => [{ username: "u1", display_name: "林舟", project_role: "manager" }, { username: "u2", display_name: "周岚", project_role: "member" }];
  stub.keyPersons = async () => ({ persons: [{ id: 1, name: "王衡", signer: true, status: "active" }] });
  stub.clientAcks = async () => ({ applies: false, acks: [] });
  stub.clientFiles = async () => ({ kinds: [], exports: [] });
  stub.researchWeekly = async () => ({ on: false });
  stub.templateUpdates = async () => ({ latest: 2, can_rebase: true, client_template: false, items: [] });
  stub.templatePacks = async () => ({ packs: [{ product: "DSM", current: { version: "v1" } }, { product: "SOC", current: { version: "v1" } }] });
  stub.clientMeetings = async () => ({ can_edit: false, items: [
    { name: "启动会", date: "2026-11-26", status: "done", slip_days: 0, arrangement: "", reason: "" },
    { name: "中期会", date: "2027-01-14", status: "upcoming", slip_days: 0, arrangement: "", reason: "" }] });
  stub.changeOrders = async () => ({ summary: { baseline: 2, contract_duration: 80, duration_effective: 0, duration_pending: 2, series: [] },
    items: [{ id: 3, reg_code: "BG-03", created_at: "2027-01-07T09:00:00", request: "增加 2 家分行访谈（虚拟）", kind_name: "范围", origin: "启动会 › 会后 › 第 7 条",
      status: "draft", status_name: "待判定", verdict: "", affects: [], impact: { duration_days: 2 } }] });
  stub.health = async () => ({ checks: { llm: "ok" } });
  stub.projectHealth = async () => ({ lights: LIGHTS, issues: [] });
  stub.gates = async () => GATES;
  stub.intake = async () => ({ card: { fields: {} } });
};
const MANAGE = (path) => render(<Routes>{["docs", "plan", "change", "exc"].map((s) => (
  <Route key={s} path={`/project/:code/${s}`} element={<DeliveryManagePage code="BANK-A" />} />))}</Routes>, path);

test("A-6 交付件：标题“交付管理”、三区块、总表补列、状态环、导出总表与节点材料链接", async () => {
  base();
  const c = await MANAGE("/project/BANK-A/docs");
  expect(c.querySelector("h1").textContent).toMatch(/^交付管理/);
  for (const h of ["交付件总表", "模板版本", "模板与样例"]) expect(heads(c)).toContain(h);
  const t = ths(c);
  for (const col of ["交付件", "所在节点", "起草", "复核", "签署", "状态", "外发 / 签回", "所用模板", "版本"]) expect(t).toContain(col);
  expect(charts(c)).toBeGreaterThan(0);
  expect(has(c, "导出总表")).toBe(true);
  expect(has(c, "中期材料", "/project/BANK-A/n3-report")).toBe(true);
  expect(has(c, "方案材料", "/project/BANK-A/n4-plan")).toBe(true);
  expect(has(c, "结项材料", "/project/BANK-A/n5-slides")).toBe(true);
  expect(has(c, "公司模板", "/settings/rules?tab=tpl")).toBe(true);
  expect(has(c, "预览模板包")).toBe(false);   // 本项目没套用模板包时不出“预览模板包”
  const row = [...c.querySelectorAll('table[aria-label="交付件总表"] tbody tr')][0];
  expect([...row.querySelectorAll("td")].slice(0, 5).map((x) => x.textContent)).toEqual(["事实清单", "中期材料", "Agent · 周岚审", "林舟", "王衡"]);
});

test("A-7 计划：甘特与关口预测、客户会议表补计划日 / 预读件 / 关口 / 状态，导出会议表", async () => {
  base();
  const c = await MANAGE("/project/BANK-A/plan");
  expect(c.querySelector("h1").textContent).toMatch(/^交付管理/);
  for (const h of ["甘特与关口预测", "客户会议表"]) expect(heads(c)).toContain(h);
  for (const col of ["会议", "计划日", "预读件", "关口", "状态"]) expect(ths(c)).toContain(col);
  expect(charts(c)).toBeGreaterThan(0);
  expect(has(c, "导出会议表")).toBe(true);
  const mid = [...c.querySelectorAll('section[aria-label="客户会议"] tbody tr')][1];
  expect(mid.textContent).toContain("②");
});

test("A-8 变更：影响对照合同基线（图）+ 登记册补 登记 / 工期影响 / 交付件影响 / 判定，来源链到出处", async () => {
  base();
  const c = await MANAGE("/project/BANK-A/change");
  expect(c.querySelector("h1").textContent).toMatch(/^交付管理/);
  for (const h of ["影响对照合同基线", "变更登记册"]) expect(heads(c)).toContain(h);
  for (const col of ["编号", "登记", "内容", "工期影响", "交付件影响", "来源", "状态", "判定"]) expect(ths(c)).toContain(col);
  expect(charts(c)).toBeGreaterThan(0);
  expect(has(c, "登记变更")).toBe(true);
  expect(has(c, "启动会 › 会后 › 第 7 条", "/project/BANK-A/n1-meet")).toBe(true);
  const r = c.querySelector('table[aria-label="变更登记表"] tbody tr');
  expect(r.textContent).toContain("01-07");
  expect(r.textContent).toContain("+2 天");
});

test("A-9 异常处理：当前异常表（异常 | 触发 | 去向 | 状态）与五维雷达", async () => {
  base();
  const c = await MANAGE("/project/BANK-A/exc");
  expect(c.querySelector("h1").textContent).toMatch(/^交付管理/);
  expect(heads(c)).toContain("当前异常");
  const t = c.querySelector('table[aria-label="当前异常表"]');
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["异常", "触发", "去向", "状态"]);
  expect(t.textContent).toContain("最长逾期 4 天");
  expect(charts(c)).toBeGreaterThan(0);
  for (const b of ["发起暂停 / 中止", "登记客户换人", "记录结论异议"]) expect(has(c, b)).toBe(true);
});

test("A-5 驾驶舱 › 交付管理：区块标题、关口表（关口 | 会议 | 计划 | 预测）、小页签按钮与“看计划”", async () => {
  base();
  const c = await render(<DeliveryBrief code="BANK-A" depth="standard" />);
  expect(heads(c)).toContain("交付管理");
  expect(ths(c).slice(0, 4)).toEqual(["关口", "会议", "计划", "预测"]);
  for (const b of ["计划", "商务与付款", "风险与变更"]) expect(acts(c).some(([x]) => x === b)).toBe(true);
  expect(c.querySelector('[role="tablist"],.u-tabs')).toBeNull();
  expect(has(c, "看计划", "/project/BANK-A/plan")).toBe(true);
  expect(c.textContent).toContain("01-14");
});

test("A-10 严格保护：五步进度图、摘要卡审签表、占位符写稿示意、不回流表头与三个按钮", async () => {
  stub.project = async () => ({ ...PROJECT, code: "GRID-B", tier: "strict", retention_months: 6 });
  stub.consents = async () => [{ id: 1, doc_ref: "同意书-01", signed_on: "2026-12-02", revoked: false }];
  stub.summaryCards = async () => [{ code: "SC-01", item: "运维值守", onsite_refs: ["〔部门 4〕"], client_reviewed_on: "2027-01-08", client_sign_ref: "审签单-01", withdrawn: false }];
  const c = await render(<StrictPage code="GRID-B" />);
  for (const h of ["五步进度", "摘要卡审签", "占位符写稿示意", "3.2 安全运维值守", "不回流 · 结项后"]) expect(heads(c)).toContain(h);
  for (const col of ["卡", "来源（占位）", "对接人审签", "机密级检测", "状态", "项", "本项目"]) expect(ths(c)).toContain(col);
  expect(charts(c)).toBeGreaterThan(0);
  expect(has(c, "下载现场工具", "/project/GRID-B/n2-prep")).toBe(true);
  expect(has(c, "上传", "/project/GRID-B/n2-prep")).toBe(true);
  expect(has(c, "导出占位符版", "/project/GRID-B/n3-report")).toBe(true);
});

test("issue 2478 页头导出总表 / 导出会议表：按钮可点，调真实导出接口并提示已登记", async () => {
  base();
  const calls = [];
  stub.docsTableExport = async (code) => { calls.push(["docs", code]); return { name: "交付件总表.xlsx" }; };
  stub.meetingsTableExport = async (code) => { calls.push(["meet", code]); return { name: "客户会议表.xlsx" }; };
  const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);
  let c = await MANAGE("/project/BANK-A/docs");
  expect(btn(c, "导出总表").disabled).toBe(false);
  await act(async () => { btn(c, "导出总表").click(); });
  expect(calls).toEqual([["docs", "BANK-A"]]);
  expect(c.textContent).toContain("已导出 交付件总表.xlsx，已自动登记");
  act(() => root.unmount()); el.remove();
  c = await MANAGE("/project/BANK-A/plan");
  await act(async () => { btn(c, "导出会议表").click(); });
  expect(calls[1]).toEqual(["meet", "BANK-A"]);
  expect(c.textContent).toContain("已导出 客户会议表.xlsx，已自动登记");
});

test("issue 2478 导出失败：按接口原因提示，按钮恢复可点", async () => {
  base();
  stub.docsTableExport = async () => { throw new Error("严格保护项目不导出"); };
  const c = await MANAGE("/project/BANK-A/docs");
  const b = [...c.querySelectorAll("button")].find((x) => x.textContent === "导出总表");
  await act(async () => { b.click(); });
  expect(c.textContent).toContain("导出失败：严格保护项目不导出");
  expect(b.disabled).toBe(false);
});
