// 六期 #1147 第二批：现场访谈 › 回收、验证（深度档），中期汇报 › 报告 替换占位页。接口打桩，只用虚拟客户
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
  useAuth: () => ({ status: "ok", user: { username: "c1", displayName: "许晴", roles: ["consultant"] }, logout: async () => {} }),
}));
vi.mock("./Deliverable.jsx", () => ({ default: ({ dcode }) => <div aria-label="交付件工作台">{dcode}</div> }));
const { BackPage, VerifyPage, ReportPage } = await import("./StepPages2.jsx");
const { AnalysisPage } = await import("./ProjectPages.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const tab = (c, t) => [...c.querySelectorAll('[role="tab"]')].find((b) => b.textContent === t);
const click = async (b) => { await act(async () => { b.click(); }); await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const PROJECT = { code: "BANK-A", industry: "银行", service: "数据安全咨询", phase_name: "调研", phase: 1, tier: "standard", week: 4,
  next_milestone: "中期汇报", depth: "standard", deliverables: [{ code: "D4", title: "差距分析报告", status: "drafting" }], confirmations: [] };
const EVS = [
  { code: "E-01", kind: "document", title: "数据安全管理制度", status: "ready", created_at: "2026-12-20T00:00:00" },
  { code: "E-02", kind: "interview", title: "访谈 · 科技部", interviewee_role: "科技部负责人", status: "ready", created_at: "2026-12-21T00:00:00" },
  { code: "E-03", kind: "observation", title: "抽样 · 生产取数审批 · SMP-01～08", status: "ready", created_at: "2026-12-22T00:00:00" },
  { code: "E-04", kind: "observation", title: "机房巡查", status: "ready", created_at: "2026-12-22T00:00:00" },
];
const MAT = { items: [{ code: "M-01", name: "第三方共享协议清单", provider: "风险部", required: true, status: "missing", status_name: "未提供",
  evidence_code: "", note: "", due_on: "2027-01-05", overdue: true }], counts: {}, required_open: 1, unlinked: [], overdue: 1, followups: [], chases: [], refusal: "" };

test("回收：三页签；资料页签有资料清单台账（逾期标红，六期 A108）与客户资料；纪要与观察不含抽样记录；访谈后待确认可直达", async () => {
  stub.project = async () => PROJECT;
  stub.evidences = async () => EVS;
  stub.materials = async () => MAT;
  stub.postInterview = async () => ({ open: 0, kinds: [], questions: [], history: [] });
  const c = await render(<BackPage code="BANK-A" />, "/project/BANK-A/n2-back");
  expect(c.querySelector("h1").textContent).toContain("回收");
  expect([...c.querySelectorAll('[role="tab"]')].map((b) => b.textContent)).toEqual(["资料", "纪要与观察", "访谈后待确认"]);
  const miss = c.querySelector('[aria-label="资料清单台账"]');
  expect(miss.textContent).toContain("第三方共享协议清单");
  expect(miss.textContent).toContain("逾期");
  expect(c.querySelector('[aria-label="客户资料"]').textContent).toContain("数据安全管理制度");
  await click(tab(c, "纪要与观察"));
  const notes = c.querySelector('[aria-label="访谈纪要与现场观察"]').textContent;
  expect(notes).toContain("机房巡查");
  expect(notes).toContain("访谈 · 科技部");
  expect(notes).not.toContain("SMP-01");   // 抽样记录归 验证 页
  await click(tab(c, "访谈后待确认"));
  expect(c.textContent).toContain("矛盾定案");
});

test("回收：严格档资料页签是摘要卡，纪要与观察不收", async () => {
  stub.project = async () => ({ ...PROJECT, tier: "strict" });
  stub.evidences = async () => [];
  const c = await render(<BackPage code="BANK-A" />, "/project/BANK-A/n2-back?tab=obs");
  expect(tab(c, "摘要卡")).toBeTruthy();
  expect(c.textContent).toContain("严格档不录纪要与观察");
  expect(c.querySelector('[aria-label="访谈纪要与现场观察"]')).toBeNull();
});

test("验证：深度档只列抽样记录，提示只记结论与样本编号；标准档提示不做", async () => {
  stub.project = async () => ({ ...PROJECT, depth: "deep" });
  stub.evidences = async () => EVS;
  let c = await render(<VerifyPage code="BANK-A" />, "/project/BANK-A/n2-verify");
  expect(c.querySelector("h1").textContent).toContain("验证");
  expect(c.querySelector('[aria-label="抽样怎么记"]').textContent).toContain("不贴配置原文");
  expect(c.textContent).toContain("符合性初判");
  expect(c.textContent).not.toMatch(/测评结论[^，。]*(为|：)/);
  const notes = c.querySelector('[aria-label="访谈纪要与现场观察"]').textContent;
  expect(notes).toContain("SMP-01");
  expect(notes).not.toContain("机房巡查");
  act(() => root.unmount()); el.remove();
  stub.project = async () => PROJECT;
  c = await render(<VerifyPage code="BANK-A" />, "/project/BANK-A/n2-verify");
  expect(c.textContent).toContain("本项目不做技术抽样验证");
});

test("报告：工作台嵌差距分析报告；判定例外、专家审阅页签；专家意见只列专家来源", async () => {
  stub.project = async () => PROJECT;
  stub.comments = async () => ({ items: [
    { key: "x1", source: "expert", seq: 3, text: "3.1 牵头部门表述需更新", status: "open" },
    { key: "x2", source: "client", seq: 2, text: "客户批注", status: "open" },
    { key: "x3", source: "expert", seq: null, text: "全文口径统一", status: "adopted" },
  ] });
  const c = await render(<ReportPage code="BANK-A" />, "/project/BANK-A/n3-report");
  expect([...c.querySelectorAll('[role="tab"]')].map((b) => b.textContent)).toEqual(["工作台", "判定例外", "专家审阅"]);
  expect(c.querySelector('[aria-label="交付件工作台"]').textContent).toBe("D4");
  await click(tab(c, "专家审阅"));
  const ex = c.querySelector('[aria-label="专家审阅"]').textContent;
  expect(ex).toContain("牵头部门");
  expect(ex).toContain("待处理 1");
  expect(ex).not.toContain("客户批注");
  const go = [...c.querySelectorAll("button")].find((b) => b.textContent === "去工作台逐条处理");
  await click(go);
  expect(c.querySelector('[aria-label="交付件工作台"]')).toBeTruthy();
  await click(tab(c, "判定例外"));
  expect(c.textContent).toContain("只看需你看的例外");
});

test("报告：本项目没有差距分析报告时给空态，不出页签", async () => {
  stub.project = async () => ({ ...PROJECT, deliverables: [{ code: "D4", title: "差距分析报告", status: "drafting", dropped: "2026-12-01" }] });
  const c = await render(<ReportPage code="BANK-A" />, "/project/BANK-A/n3-report");
  expect(c.textContent).toContain("本项目没有这份报告");
  expect(c.querySelector('[role="tab"]')).toBeNull();
});

test("事实页不再放访谈后待确认与差距判定，改为链到 回收 与 报告", async () => {
  stub.project = async () => PROJECT;
  const c = await render(<AnalysisPage code="BANK-A" />, "/project/BANK-A/n3-facts");
  const hrefs = [...c.querySelectorAll("a")].map((a) => a.getAttribute("href"));
  expect(hrefs).toContain("/project/BANK-A/n2-back?tab=follow");
  expect(hrefs).toContain("/project/BANK-A/n3-report?tab=judge");
});
