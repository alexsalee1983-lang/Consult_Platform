// 六期 #1180：中期汇报 › 事实 = 事实清单工作台（54-v4 n3-facts），替换四期分析页；
// 专家判断台并入 报告 › 判定例外，方案取舍并入 方案与制度 › 目标方案。接口打桩，只用虚拟客户。
import { readFileSync } from "node:fs";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};   // 未填的接口一直挂起
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => (stub[k] || (() => new Promise(() => {})))(...a) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "c1", displayName: "林舟", roles: ["consultant"] }, logout: async () => {} }),
}));
vi.mock("./Deliverable.jsx", () => ({ default: ({ dcode }) => <div aria-label="交付件工作台">{dcode}</div> }));
const { FactsPage, MissingFacts, sourceParts } = await import("./FactsPage.jsx");
const { ReportPage } = await import("./StepPages2.jsx");
const { PlanPolicyPage } = await import("./PlanPolicy.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = null; for (const k in stub) delete stub[k]; });
const click = async (b) => { await act(async () => { b.click(); }); await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent.includes(t));

const PROJECT = { code: "BANK-A", industry: "银行", service: "数据安全咨询", phase_name: "分析", phase: 2, tier: "standard", week: 6,
  next_milestone: "中期汇报", depth: "standard", deliverables: [{ code: "D4", title: "差距分析报告", status: "drafting" }], confirmations: [] };
const F = (id, o) => ({ id, qid: `DSM-X-00${id}`, control: "", kind: "closed", respondent_role: "科技部负责人", value: "B", label: "有书面规定",
  text: "", fact_status: "auto", conflict: false, confirmed_role: "", confirmed_at: null, channel: "self", source: "document", credibility: 3,
  spot_check: "", domain: "组织与职责", ...o });
const FACTS = [
  F(1, { label: "设有数据安全牵头部门", report: ["2 发现表", "5 分域分析"], options: [{ key: "A", label: "没有" }, { key: "B", label: "有书面规定" }] }),
  F(2, { domain: "数据共享", label: "共享前做影响评估", fact_status: "pending", conflict: true, source: "oral", credibility: 2, channel: "onsite",
    options: [{ key: "A", label: "未做影响评估" }, { key: "B", label: "共享前做影响评估" }] }),
  F(3, { qid: "DSM-X-002", domain: "数据共享", label: "共享前做影响评估", respondent_role: "风险部", value: "A", fact_status: "pending", conflict: true, source: "self", credibility: 1 }),
  F(4, { domain: "数据出境", label: "已完成出境备案", fact_status: "evidence", source: "self", credibility: 1 }),
  F(5, { domain: "数据共享", label: "旧答案", fact_status: "superseded" }),
];

test("n3-facts 挂事实清单工作台，不再挂四期分析页", () => {
  const app = readFileSync("src/App.jsx", "utf8");
  expect(app).toMatch(/"n3-facts": Facts\b/);
  expect(app).not.toMatch(/"n3-facts": Analysis\b/);
});

test("事实清单：按域大纲、置信计数口径；F 编号与来源列；默认低置信视图与四档筛选；依据栏；待确认清零前不能提交", async () => {
  stub.project = async () => PROJECT;
  stub.surveyFacts = async () => FACTS;
  stub.surveySpotChecks = async () => [];
  stub.d3Confirm = async () => ({ round: null, status: "", counts: {}, items: [], missing: [], done: false });
  const c = await render(<FactsPage code="BANK-A" />, "/project/BANK-A/n3-facts");
  expect(c.querySelector("h1").textContent).toContain("事实清单");
  const ol = c.querySelector('[aria-label="大纲"]').textContent;
  for (const d of ["组织与职责", "数据共享", "数据出境"]) expect(ol).toContain(d);
  const st = c.querySelector('[aria-label="事实状态"]').textContent;
  expect(st).toContain("高置信 1");
  expect(st).toContain("低置信 1 条待确认");     // 低置信数 = 待确认的低置信
  expect(st).toContain("待你确认 2");
  expect(st).toContain("冲突 2");
  expect(st).toContain("缺证 1");
  const cond = c.querySelector('[aria-label="条件"]').textContent;
  expect(cond).toContain("低置信 1 条待确认");
  expect(cond).toContain("冲突 2 条待定案");
  expect(cond).toContain("客户确认：中期汇报（分析 → 设计）前须全部闭环");   // #1243：D3 客户确认关口后移
  // 工作台外壳：版本、导入离线修改、导入客户批注、导出
  const wb = c.querySelector('[aria-label="事实清单 工作台"]').textContent;
  for (const t of ["v0 草稿", "表格视图", "导入离线修改", "导入客户批注", "导出（自动登记）"]) expect(wb).toContain(t);
  const tbl = c.querySelector('[aria-label="事实表"]');
  expect(tbl.textContent).toContain("F-02");
  expect(tbl.textContent).toContain("共享前做影响评估");
  expect(tbl.textContent).toContain("已完成出境备案");
  expect(tbl.textContent).not.toContain("设有数据安全牵头部门");   // 高置信自动确认的默认不列
  expect(tbl.textContent).not.toContain("旧答案");
  expect(tbl.textContent).toContain("问卷×1");                      // 来源引用
  const seg = c.querySelector('[aria-label="筛选"]').textContent;
  for (const t of ["低置信 3", "全部 4", "按来源", "被报告引用 1"]) expect(seg).toContain(t);
  await click(btn(c, "全部 4"));
  expect(c.querySelector('[aria-label="事实表"]').textContent).toContain("设有数据安全牵头部门");
  await click(btn(c, "被报告引用"));
  expect(c.querySelector('[aria-label="事实表"]').textContent).toContain("设有数据安全牵头部门");
  expect(c.querySelector('[aria-label="事实表"]').textContent).not.toContain("已完成出境备案");
  await click(btn(c, "低置信"));
  // 依据栏：点一条事实看来源与同题其他回答（冲突）
  await click([...c.querySelectorAll('[aria-label="事实表"] button')].find((b) => b.textContent.includes("共享前做影响评估")));
  await click(btn(c, "依据"));
  const basis = c.querySelector('[aria-label="依据"]').textContent;
  expect(basis).toContain("科技部负责人");
  expect(basis).toContain("风险部");
  expect(basis).toContain("访谈口述");
  // 右栏三页签
  const tabs = [...c.querySelectorAll('[aria-label="右栏页签"] [role="tab"]')].map((t) => t.textContent);
  expect(tabs).toEqual(["审阅", "依据", "版本"]);
  expect(c.querySelector('[aria-label="回写规则"]').textContent).toContain("回写规则：改事实");
  // 提交：还有待确认时不能提交
  expect(btn(c, "确认并开始判定").disabled).toBe(true);
  expect(c.querySelector('[aria-label="提交"]').textContent).toContain("还有 2 条待你确认");
  const rels = [...c.querySelectorAll("a")].map((a) => a.getAttribute("href"));
  expect(rels).toContain("/project/BANK-A/n3-report?tab=judge");
  expect(rels).toContain("/project/BANK-A/n2-back?tab=docs");
  expect(c.textContent).not.toMatch(/\bD[1-9]\b|DSM-X/);   // 不出现题号、交付件代码；事实编号用 F-xx
});

test("改事实回写：显示已改与报告重算；标缺证；确认要填确认人角色", async () => {
  let facts = FACTS;
  stub.project = async () => PROJECT;
  stub.surveyFacts = async () => facts;
  stub.surveySpotChecks = async () => [];
  stub.d3Confirm = async () => ({ round: null, items: [] });
  stub.needEvidence = vi.fn(async () => ({}));
  stub.confirmSurveyFact = vi.fn(async () => ({}));
  stub.reviseSurveyFact = vi.fn(async (code, id, value) => {
    const r = { ...FACTS[1], id: 9, value, label: "未做影响评估", channel: "revise", fact_status: "confirmed", conflict: false, report: ["2 发现表", "5 分域分析"] };
    facts = [FACTS[0], r, FACTS[3]];
    return r;
  });
  const c = await render(<FactsPage code="BANK-A" />, "/project/BANK-A/n3-facts");
  const row = (t) => [...c.querySelectorAll('[aria-label="事实表"] tr')].find((r) => r.textContent.includes(t));
  expect(btn(row("F-02"), "确认").disabled).toBe(true);     // 没填确认人角色
  await click(btn(row("F-03"), "标缺证"));
  expect(stub.needEvidence).toHaveBeenCalledWith("BANK-A", 3);
  const input = c.querySelector('input[aria-label="确认人角色"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "科技部负责人");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(btn(row("F-02"), "改"));
  const sel = c.querySelector('select[aria-label="改 F-02"]');
  await act(async () => { sel.value = "A"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  await click(btn(row("F-02"), "保存"));
  expect(stub.reviseSurveyFact).toHaveBeenCalledWith("BANK-A", 2, "A", "科技部负责人");
  const r9 = row("F-09").textContent;
  expect(r9).toContain("已改");
  expect(r9).toContain("报告 2 发现表、5 分域分析 已重算");
  expect(c.textContent).toContain("相关小节标“需更新”");
});

test("v1 已确认、新证据到后 v1.1 重新定稿；客户已确认的只读", async () => {
  stub.project = async () => PROJECT;
  stub.surveyFacts = async () => [FACTS[0]];
  stub.surveySpotChecks = async () => [];
  stub.d3Confirm = async () => ({ round: 7, status: "confirmed", done: true, missing: [], counts: {}, items: [{ id: 1, key: "DSM-X-001", resolved: true, result: "agree" }] });
  let c = await render(<FactsPage code="BANK-A" />, "/project/BANK-A/n3-facts");
  expect(c.querySelector('[aria-label="事实清单 工作台"]').textContent).toContain("v1 已确认");
  expect(c.textContent).toContain("事实清单 v1 已确认");
  await click(btn(c.querySelector('[aria-label="筛选"]'), "全部"));
  expect(c.querySelector('[aria-label="事实表"]').textContent).toContain("客户已确认 · 只读");
  act(() => root.unmount()); el.remove(); root = null;
  stub.d3Confirm = async () => ({ round: 7, status: "confirmed", done: false, missing: ["上一轮确认后新出现 1 条事实"], counts: {}, items: [] });
  c = await render(<FactsPage code="BANK-A" />, "/project/BANK-A/n3-facts");
  expect(c.querySelector('[aria-label="事实清单 工作台"]').textContent).toContain("v1.1 草稿");
  expect(c.textContent).toContain("基于 v1 重新打开 → v1.1 草稿");
});

test("导出与导入客户批注走 D3 客户确认版", async () => {
  stub.project = async () => PROJECT;
  stub.surveyFacts = async () => FACTS;
  stub.surveySpotChecks = async () => [];
  stub.d3Confirm = async () => ({ round: 3, status: "open", counts: { unanswered: 2 }, items: [{ id: 5, key: "DSM-X-002", fact: "共享前做影响评估：否", result: "dispute", result_name: "有异议", value: "", resolved: false }], missing: [], done: false });
  stub.d3ConfirmExport = vi.fn(async () => ({ name: "确认版.xlsx" }));
  stub.d3ConfirmImport = vi.fn(async () => ({ round: 3, agree: 4, dispute: 1, skipped: 0 }));
  stub.d3ConfirmResolve = vi.fn(async () => ({}));
  const c = await render(<FactsPage code="BANK-A" />, "/project/BANK-A/n3-facts");
  expect(c.querySelector('[aria-label="事实清单 工作台"]').textContent).toContain("客户确认中");
  await click(btn(c, "导出（自动登记）"));
  expect(stub.d3ConfirmExport).toHaveBeenCalledWith("BANK-A");
  const file = new File(["x"], "back.xlsx");
  const inp = c.querySelector('input[aria-label="导入客户批注"]');
  Object.defineProperty(inp, "files", { value: [file] });
  await act(async () => { inp.dispatchEvent(new Event("change", { bubbles: true })); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(stub.d3ConfirmImport).toHaveBeenCalledWith("BANK-A", file);
  expect(c.textContent).toContain("认可 4 条，有异议 1 条");
  // 审阅页签：客户异议逐条处理
  expect(c.querySelector('[aria-label="审阅"]').textContent).toContain("客户异议 1");
  await click(btn(c.querySelector('[aria-label="审阅"]'), "认可"));
  expect(stub.d3ConfirmResolve).toHaveBeenCalledWith("BANK-A", 5, "accept");
});

test("标缺证的事实进 现场访谈 › 回收", async () => {
  stub.surveyFacts = async () => FACTS;
  const c = await render(<MissingFacts code="BANK-A" />, "/project/BANK-A/n2-back");
  const t = c.querySelector('[aria-label="缺证事实"]').textContent;
  expect(t).toContain("缺证事实 1");
  expect(t).toContain("F-04");
  expect(t).toContain("已完成出境备案");
});

test("专家判断台并入 报告 › 判定例外", async () => {
  stub.project = async () => PROJECT;
  stub.analysisDesk = async () => ({ groups: [{ key: "g1", name: "冲突定案", action: "选一个", items: [] }], other: [], sign: [], history: [], counts: {} });
  stub.cardEvidence = async () => ({ evidence: {} });
  const c = await render(<ReportPage code="BANK-A" />, "/project/BANK-A/n3-report?tab=judge");
  expect(c.textContent).toContain("只看需你看的例外");
  expect(c.textContent).toContain("六类判断都处理完了");
});

test("方案取舍并入 方案与制度 › 目标方案", async () => {
  stub.project = async () => PROJECT;
  stub.tradeoffs = async () => ({ job: { status: "" }, constraints: [], questions: [], decided: [] });
  const c = await render(<PlanPolicyPage code="BANK-A" />, "/project/BANK-A/n4-plan");
  expect(c.querySelector('[aria-label="方案取舍"]')).toBeTruthy();
});

test("单 1232 事实清单来源构成环（54 v4 去文字墙）：按来源计数、占比，旁边一句结论", async () => {
  expect(sourceParts([{ source: "document" }, { source: "document" }, { source: "oral" }, { source: "x" }])
    .map((x) => [x.label, x.value, x.pct])).toEqual([["资料", 2, 50], ["访谈口述", 1, 25], ["未注明", 1, 25]]);
  stub.project = async () => PROJECT;
  stub.surveyFacts = async () => FACTS;
  stub.surveySpotChecks = async () => [];
  stub.d3Confirm = async () => ({ round: null, status: "", counts: {}, items: [], missing: [], done: false });
  const c = await render(<FactsPage code="BANK-A" />, "/project/BANK-A/n3-facts");
  const ring = c.querySelector('[aria-label="来源构成"]');
  expect(ring.querySelector('svg[aria-label="事实来源构成"]')).toBeTruthy();
  expect(ring.textContent).toContain("资料");
  expect(ring.textContent).toContain("有资料或现场证据支撑");
});
