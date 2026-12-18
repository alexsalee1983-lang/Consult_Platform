// 六期 #1147 第二批：现场访谈 › 回收、验证（深度交付），中期汇报 › 报告 替换占位页。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const stub = {};   // 未填的接口一直挂起
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (k === "research"   // issue 1595：现场调研子接口 api.research.*，未填的一直挂起
    ? new Proxy({}, { get: (__, j) => (...a) => (stub.research?.[j] || (() => new Promise(() => {})))(...a) })
    : (...a) => (stub[k] || (() => new Promise(() => {})))(...a)) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "c1", displayName: "许晴", roles: ["consultant"] }, logout: async () => {} }),
}));
vi.mock("./Deliverable.jsx", () => ({ default: ({ dcode }) => <div aria-label="交付件工作台">{dcode}</div> }));
vi.mock("../components/OnsiteResearch.jsx", () => ({
  SessionsTab: ({ code }) => <div aria-label="场次页签">{code}</div>,
  ResearchOverview: () => <div aria-label="取证矩阵主图" />,
}));
const { ReportPage, OnsiteRunPage, parseSample, backSegments } = await import("./StepPages2.jsx");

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
const DAILY = { missing: { items: [{ name: "第三方共享协议清单", provider: "风险部", due_on: "2027-01-05", overdue: true }] } };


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


test("单 1232 回收分段：已回收 / 未到期 / 逾期", () => {
  expect(backSegments(3, [{ overdue: true }, { overdue: false }]).map((x) => x.value)).toEqual([3, 1, 1]);
});

// ---- issue 1595（A238）：现场调研 一页三页签 总览 · 场次 · 回收（总成 5.13.3、5.15；演示 v10 p59-onsite） ----
const tabsOf = (c) => [...c.querySelectorAll('[role="tab"]')].map((b) => b.textContent);
const RS = { sessions: [
  { id: 1, day: "2026-12-17", status: "planned", receivables: 2 },
  { id: 2, day: "2026-12-17", status: "live", receivables: 1 },
  { id: 3, day: "2026-12-16", status: "confirmed", receivables: 0 }] };
const stubResearch = () => {
  stub.research = { sessions: async () => RS, asks: async () => ({ asks: [{ id: 1 }, { id: 2 }, { id: 3 }] }),
    daily: async () => ({ day: "2026-12-17", sessions: 2 }) };
};

test("issue 1595：现场调研三页签 总览 · 场次 · 回收，默认场次；无驻场日报、调研助手、访谈记录旧页签", async () => {
  stub.project = async () => PROJECT;
  stub.evidences = async () => EVS;
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run");
  expect(c.querySelector("h1").textContent).toContain("现场调研");
  expect(tabsOf(c)).toEqual(["总览", "场次", "回收"]);
  expect(tab(c, "场次").getAttribute("aria-selected")).toBe("true");
  expect(c.querySelector('[aria-label="场次页签"]')).toBeTruthy();
  expect(c.textContent).not.toContain("驻场日报");
  expect(c.textContent).not.toContain("调研助手");
});

test("issue 1595：总览 主图取证矩阵，原六块收成一行数字链接（今日场次 · 未闭合追问 · 应收待导入）", async () => {
  stub.project = async () => PROJECT;
  stub.evidences = async () => EVS;
  stubResearch();
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=ov");
  expect(c.querySelector('[aria-label="取证矩阵主图"]')).toBeTruthy();
  expect(c.querySelector('[aria-label="现场总览"]')).toBeNull();   // 旧六块下线
  const line = c.querySelector('[aria-label="现场调研数字"]');
  expect(line.textContent.replace(/\s+/g, "")).toContain("今日场次2");
  expect(line.textContent.replace(/\s+/g, "")).toContain("未闭合追问3");
  expect(line.textContent.replace(/\s+/g, "")).toContain("应收待导入3份");
  const hrefs = [...line.querySelectorAll("a")].map((a) => a.getAttribute("href"));
  expect(hrefs).toEqual(["/project/BANK-A/n2-run?tab=sess", "/project/BANK-A/n2-run?tab=collect", "/project/BANK-A/n2-run?tab=collect"]);
  expect(c.textContent).not.toContain("驻场日报");
});

test("issue 1595：回收 一页叠放 导入拖放区 → 追问清单 → 台账（还缺的资料、客户资料）→ 纪要与观察；导入只在这里", async () => {
  stub.project = async () => PROJECT;
  stub.evidences = async () => EVS;
  stub.onsiteDaily = async () => DAILY;
  stub.postInterview = async () => ({ open: 0, kinds: [], questions: [], history: [] });
  stub.materials = async () => ({ items: [], counts: {}, required_open: 0, unlinked: [], overdue: 0, chases: [], refusal: "" });
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  const order = ["资料回流", "追问清单", "还缺的资料", "客户资料", "访谈纪要与现场观察"]
    .map((l) => c.querySelector(`[aria-label="${l}"]`));
  expect(order.every(Boolean)).toBe(true);
  for (let i = 1; i < order.length; i++) expect(order[i - 1].compareDocumentPosition(order[i]) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(c.querySelector('[aria-label="还缺的资料"]').textContent).toContain("第三方共享协议清单");
  expect(c.querySelector('[aria-label="客户资料"]').textContent).toContain("数据安全管理制度");
  const notes = c.querySelector('[aria-label="访谈纪要与现场观察"]').textContent;
  expect(notes).toContain("机房巡查");
  expect(notes).toContain("访谈 · 科技部");
  expect(c.querySelector('[aria-label="抽样结果"]')).toBeNull();   // 标准深度不出技术验证抽样
});

test("issue 1595：回收 严格保护只收摘要卡，纪要与观察不收", async () => {
  stub.project = async () => ({ ...PROJECT, tier: "strict" });
  stub.evidences = async () => [];
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  expect(c.textContent).toContain("严格保护不录纪要与观察");
  expect(c.querySelector('[aria-label="访谈纪要与现场观察"]')).toBeNull();
  expect(c.querySelector('[aria-label="资料回流"]')).toBeNull();
});

test("单 1232 / issue 1595 技术验证抽样（深度交付，回收页签）：拆出控制点、样本编号、初判；原文留存计数并提示", async () => {
  expect(parseSample("抽样 · 测试数据脱敏 · SMP-09～13 · 不符合")).toEqual({ control: "测试数据脱敏", ids: "SMP-09～13", verdict: "不符合" });
  expect(parseSample("抽样 · 分级标注 · SMP-20").verdict).toBe("");
  stub.project = async () => ({ ...PROJECT, depth: "deep" });
  stub.evidences = async () => [
    { code: "E-11", kind: "observation", title: "抽样 · 测试数据脱敏 · SMP-09～13 · 不符合", status: "ready", created_at: "2026-12-22T00:00:00" },
    { code: "E-12", kind: "observation", title: "抽样 · 外包账号回收 · SMP-14～19 · 符合", status: "ready", created_at: "2026-12-22T00:00:00" },
    { code: "E-13", kind: "document", title: "抽样配置导出", status: "parsed", created_at: "2026-12-22T00:00:00" },
  ];
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  expect(c.querySelector('[aria-label="抽样汇总"]').textContent).toContain("不符合 1");
  expect(c.querySelector('[aria-label="抽样汇总"]').textContent).toContain("原文留存 1");
  expect(c.textContent).toContain("有原文留存");
  const t = c.querySelector('[aria-label="抽样结果表"]');
  expect(t.querySelector(".c-r").textContent).toBe("不符合");
  expect(t.querySelector(".c-g").textContent).toBe("符合");
  expect(c.textContent).not.toMatch(/测评结论[^，。]*(为|：)/);
});

