// 六期 #1147 第二批：回收、验证（深度交付），中期汇报 › 报告 替换占位页；A237（总成 5.13）起回收、技术验证是 现场调研 的页签。接口打桩，只用虚拟客户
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
const { ReportPage, OnsiteRunPage, parseSample, backSegments, runTabs } = await import("./StepPages2.jsx");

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
const sub = (c, t) => [...c.querySelectorAll('[aria-label="回收页签"] [role="tab"]')].find((b) => b.textContent === t);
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

test("回收：三页签；资料页签有还缺的资料（逾期标红）与客户资料；纪要与观察不含抽样记录；访谈后待确认可直达", async () => {
  stub.project = async () => PROJECT;
  stub.evidences = async () => EVS;
  stub.onsiteDaily = async () => DAILY;
  stub.postInterview = async () => ({ open: 0, kinds: [], questions: [], history: [] });
  stub.materials = async () => ({ items: [], counts: {}, required_open: 0, unlinked: [], overdue: 0, chases: [], refusal: "" });
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect");
  expect(c.querySelector("h1").textContent).toContain("现场调研");
  expect(tab(c, "回收").getAttribute("aria-selected")).toBe("true");
  expect(c.querySelector('[aria-label="资料回流"]').textContent).toContain("资料回流");   // #1232 资料页签导入栏（issue 1336 改名资料回流）
  expect([...c.querySelectorAll('[aria-label="回收页签"] [role="tab"]')].map((b) => b.textContent)).toEqual(["资料", "观察", "访谈后待确认"]);   // 54 v4 页签名
  const bar = c.querySelector('[aria-label="资料回收进度"]');
  expect(bar.textContent).toContain("已回收 1");
  expect(bar.textContent).toContain("逾期 1");
  expect(bar.querySelector('svg[aria-label="资料回收分段进度条"]')).toBeTruthy();
  const miss = c.querySelector('[aria-label="还缺的资料"]');
  expect(miss.textContent).toContain("第三方共享协议清单");
  expect(miss.textContent).toContain("逾期");
  expect(c.querySelector('[aria-label="客户资料"]').textContent).toContain("数据安全管理制度");
  await click(sub(c, "观察"));
  expect(tab(c, "回收").getAttribute("aria-selected")).toBe("true");   // 子页签记在 sub，不把外层页签切走
  const notes = c.querySelector('[aria-label="访谈纪要与现场观察"]').textContent;
  expect(notes).toContain("机房巡查");
  expect(notes).toContain("访谈 · 科技部");
  expect(notes).not.toContain("SMP-01");   // 抽样记录归 技术验证 页签
  await click(sub(c, "访谈后待确认"));
  expect(c.textContent).toContain("矛盾定案");
});

test("回收：严格保护资料页签是摘要卡，纪要与观察不收", async () => {
  stub.project = async () => ({ ...PROJECT, tier: "strict" });
  stub.evidences = async () => [];
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=collect&sub=obs");
  expect(sub(c, "摘要卡")).toBeTruthy();
  expect(c.textContent).toContain("严格保护不录纪要与观察");
  expect(c.querySelector('[aria-label="访谈纪要与现场观察"]')).toBeNull();
});

test("技术验证：深度交付只列抽样记录，提示只记结论与样本编号；标准档不显示该页签（A237）", async () => {
  stub.project = async () => ({ ...PROJECT, depth: "deep" });
  stub.evidences = async () => EVS;
  let c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=tech");
  expect(tab(c, "技术验证").getAttribute("aria-selected")).toBe("true");
  expect(c.querySelector('[aria-label="抽样怎么记"]').textContent).toContain("不贴配置原文");
  expect(c.textContent).toContain("符合性初判");
  expect(c.textContent).not.toMatch(/测评结论[^，。]*(为|：)/);
  const notes = c.querySelector('[aria-label="访谈纪要与现场观察"]').textContent;
  expect(notes).toContain("SMP-01");
  expect(notes).not.toContain("机房巡查");
  const res = c.querySelector('[aria-label="抽样结果"]');   // #1232 抽样结果表与汇总
  expect(c.querySelector('[aria-label="抽样汇总"]').textContent.replace(/\s+/g, "")).toBe("样本1不符合0原文留存0");
  expect(res.querySelector('[aria-label="抽样结果表"]').textContent).toContain("生产取数审批");
  act(() => root.unmount()); el.remove();
  stub.project = async () => PROJECT;
  c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=tech");
  expect(tab(c, "技术验证")).toBeUndefined();
  expect(tab(c, "总览").getAttribute("aria-selected")).toBe("true");   // 标准档的旧验证地址回到默认页签
  expect(c.querySelector('[aria-label="抽样怎么记"]')).toBeNull();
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

test("单 1232 验证：标题拆出控制点、样本编号、初判；不符合计数；以“抽样”开头的资料原件计原文留存并提示", async () => {
  expect(parseSample("抽样 · 测试数据脱敏 · SMP-09～13 · 不符合")).toEqual({ control: "测试数据脱敏", ids: "SMP-09～13", verdict: "不符合" });
  expect(parseSample("抽样 · 分级标注 · SMP-20").verdict).toBe("");
  stub.project = async () => ({ ...PROJECT, depth: "deep" });
  stub.evidences = async () => [
    { code: "E-11", kind: "observation", title: "抽样 · 测试数据脱敏 · SMP-09～13 · 不符合", status: "ready", created_at: "2026-12-22T00:00:00" },
    { code: "E-12", kind: "observation", title: "抽样 · 外包账号回收 · SMP-14～19 · 符合", status: "ready", created_at: "2026-12-22T00:00:00" },
    { code: "E-13", kind: "document", title: "抽样配置导出", status: "parsed", created_at: "2026-12-22T00:00:00" },
  ];
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run?tab=tech");
  expect(c.querySelector('[aria-label="抽样汇总"]').textContent).toContain("不符合 1");
  expect(c.querySelector('[aria-label="抽样汇总"]').textContent).toContain("原文留存 1");
  expect(c.textContent).toContain("有原文留存");
  const t = c.querySelector('[aria-label="抽样结果表"]');
  expect(t.querySelector(".c-r").textContent).toBe("不符合");
  expect(t.querySelector(".c-g").textContent).toBe("符合");
});

test("单 1232 回收分段：已回收 / 未到期 / 逾期", () => {
  expect(backSegments(3, [{ overdue: true }, { overdue: false }]).map((x) => x.value)).toEqual([3, 1, 1]);
});

test("单 1232 现场（54 v4）：总览 ｜ 调研助手 ｜ 访谈记录 ｜ 观察 ｜ 驻场日报 ｜ 回收（A237）；调研助手全屏页下线并入页签；访谈记录只列访谈、观察不含抽样", async () => {
  stub.project = async () => PROJECT;
  stub.evidences = async () => EVS;
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run");
  expect([...c.querySelectorAll('[role="tab"]')].map((b) => b.textContent)).toEqual(["总览", "场次", "调研助手", "访谈记录", "观察", "驻场日报", "回收"]);
  expect(runTabs("deep").map((t) => t[1])).toEqual(["总览", "场次", "调研助手", "访谈记录", "观察", "技术验证", "驻场日报", "回收"]);   // A237：技术验证只深度交付
  expect(c.querySelector('[aria-label="现场总览"]')).toBeTruthy();
  expect(c.querySelector('a[href="/project/BANK-A/survey"]')).toBeNull();
  expect(c.querySelector('a[href="/project/BANK-A/n2-run?tab=survey"]')).toBeTruthy();
  await click(tab(c, "访谈记录"));
  let notes = c.querySelector('[aria-label="访谈纪要与现场观察"]').textContent;
  expect(notes).toContain("访谈 · 科技部");
  expect(notes).not.toContain("机房巡查");
  expect(c.querySelector('[aria-label="在线记录本场"]')).toBeTruthy();   // 第三批：在线记录本场只在访谈记录页签
  await click(tab(c, "观察"));
  expect(c.querySelector('[aria-label="在线记录本场"]')).toBeNull();
  notes = c.querySelector('[aria-label="访谈纪要与现场观察"]').textContent;
  expect(notes).toContain("机房巡查");
  expect(notes).not.toContain("SMP-01");
  stub.onsiteDaily = async () => { throw new Error("boom"); };
  await click(tab(c, "驻场日报"));
  expect(c.querySelector('[aria-label="访谈纪要与现场观察"]')).toBeNull();
});

test("issue 1360 现场总览（54 v4 n2-run ov）：场次、本场先确认、题目覆盖率、未问转补充、访谈中新增、还缺资料六块 + 场次表", async () => {
  stub.project = async () => PROJECT;
  stub.evidences = async () => EVS;
  stub.onsiteDaily = async () => ({ interviews: { done: 1, total: 2 }, materials: { total: 2 }, conflicts: { total: 1 },
    missing: { count: 1, overdue: 1, items: [] }, pending_confirm: { count: 0 } });
  stub.surveyAgenda = async () => ({ counts: { questions: 4 }, manual: [], roles: [
    { role: "科技部负责人", agenda: [{ qid: "S-07", text: "牵头部门", reason: "conflict" }, { qid: "S-12", text: "出境报告", reason: "insufficient" }] }] });
  stub.surveyFacts = async () => [
    { qid: "S-07", fact_status: "confirmed", value: "A", text: "" },
    { qid: "S-12", fact_status: "pending", value: "B", text: "" },
    { qid: "S-13", fact_status: "superseded", value: "B", text: "" },
    { qid: "S-14", fact_status: "auto", value: "", text: "有制度" },
  ];
  stub.interviewSaved = async () => ({ sessions: [
    { name: "王某", role: "科技部负责人", date: "2026-12-15", start: "09:30", end: "11:00" },
    { name: "李某", role: "风险部负责人", date: "2026-12-16", start: "09:30", end: "11:00" },
  ] });
  const c = await render(<OnsiteRunPage code="BANK-A" />, "/project/BANK-A/n2-run");
  const ov = c.querySelector('[aria-label="现场总览"]').textContent;
  expect(ov).toContain("场次1 / 2");
  expect(ov).toContain("本场先确认1 / 2");
  expect(ov).toContain("题目覆盖率75%");
  expect(ov).toContain("未问转补充1");
  expect(ov).toContain("访谈中新增3");
  expect(ov).toContain("资料 2 · 疑点 1");
  expect(ov).toContain("还缺资料1");
  const rows = [...c.querySelectorAll('table[aria-label="现场场次"] tbody tr')].map((r) => r.textContent);
  expect(rows).toHaveLength(2);
  expect(rows[0]).toContain("S-01");
  expect(rows[0]).toContain("科技部负责人");
  expect(rows[0]).toContain("已记录");
  expect(rows[1]).toContain("未开始");
});
