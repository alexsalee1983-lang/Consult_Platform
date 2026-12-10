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
const { FactsPage } = await import("./FactsPage.jsx");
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
  F(1, { label: "设有数据安全牵头部门" }),
  F(2, { domain: "数据共享", label: "共享前做影响评估", fact_status: "pending", conflict: true, source: "oral", credibility: 2 }),
  F(3, { qid: "DSM-X-002", domain: "数据共享", label: "共享前做影响评估", respondent_role: "风险部", value: "A", fact_status: "pending", conflict: true, source: "self", credibility: 1 }),
  F(4, { domain: "数据出境", label: "已完成出境备案", fact_status: "evidence", source: "self", credibility: 1 }),
  F(5, { domain: "数据共享", label: "旧答案", fact_status: "superseded" }),
];

test("n3-facts 挂事实清单工作台，不再挂四期分析页", () => {
  const app = readFileSync("src/App.jsx", "utf8");
  expect(app).toMatch(/"n3-facts": Facts\b/);
  expect(app).not.toMatch(/"n3-facts": Analysis\b/);
});

test("事实清单：按域大纲、置信分级；默认只列低置信与冲突；依据栏；待确认清零前不能提交", async () => {
  stub.project = async () => PROJECT;
  stub.surveyFacts = async () => FACTS;
  stub.surveySpotChecks = async () => [];
  stub.confirmSurveyFact = vi.fn(async () => ({}));
  const c = await render(<FactsPage code="BANK-A" />, "/project/BANK-A/n3-facts");
  expect(c.querySelector("h1").textContent).toContain("事实清单");
  const ol = c.querySelector('[aria-label="大纲"]').textContent;
  for (const d of ["组织与职责", "数据共享", "数据出境"]) expect(ol).toContain(d);
  const st = c.querySelector('[aria-label="事实状态"]').textContent;
  expect(st).toContain("高置信 1");
  expect(st).toContain("待你确认 2");
  expect(st).toContain("冲突 2");
  expect(st).toContain("缺证 1");
  const tbl = c.querySelector('[aria-label="事实表"]').textContent;
  expect(tbl).toContain("共享前做影响评估");
  expect(tbl).toContain("已完成出境备案");
  expect(tbl).not.toContain("设有数据安全牵头部门");   // 高置信自动确认的默认不列
  expect(tbl).not.toContain("旧答案");
  await click(btn(c, "看全部"));
  expect(c.querySelector('[aria-label="事实表"]').textContent).toContain("设有数据安全牵头部门");
  // 依据栏：点一条事实看来源与同题其他回答（冲突）
  await click([...c.querySelectorAll('[aria-label="事实表"] button')].find((b) => b.textContent.includes("共享前做影响评估")));
  const basis = c.querySelector('[aria-label="依据"]').textContent;
  expect(basis).toContain("科技部负责人");
  expect(basis).toContain("风险部");
  expect(basis).toContain("访谈口述");
  // 提交：还有待确认时不能提交
  const go = btn(c, "确认并开始判定");
  expect(go.disabled).toBe(true);
  expect(c.querySelector('[aria-label="提交"]').textContent).toContain("还有 2 条待你确认");
  // 确认动作复用事实确认件
  expect(c.querySelector('[aria-label="事实确认"]')).toBeTruthy();
  const rels = [...c.querySelectorAll("a")].map((a) => a.getAttribute("href"));
  expect(rels).toContain("/project/BANK-A/n3-report?tab=judge");
  expect(rels).toContain("/project/BANK-A/n2-back?tab=docs");
  expect(c.textContent).not.toMatch(/\bD[1-9]\b|DSM-X/);   // 不出现内部编号
});

test("事实清单：待确认清零后提交 = 去 报告 › 判定例外", async () => {
  stub.project = async () => PROJECT;
  stub.surveyFacts = async () => [FACTS[0], FACTS[3]];
  stub.surveySpotChecks = async () => [];
  const c = await render(<FactsPage code="BANK-A" />, "/project/BANK-A/n3-facts");
  const go = c.querySelector('[aria-label="提交"] a');
  expect(go.textContent).toBe("确认并开始判定");
  expect(go.getAttribute("href")).toBe("/project/BANK-A/n3-report?tab=judge");
  expect(c.querySelector('[aria-label="提交"]').textContent).toContain("缺证 1 条");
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
