// 六期 A157（#972）：项目内页面“空”与“取数失败”要分开；404 回全局导航；DeliverableHome 不再静默跳走；顾问对话回来源页。接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);   // Node 25+ 自带的 localStorage 会盖住 jsdom 的
const stub = {};   // 未填的接口一直挂起
const calls = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => { calls[k] = (calls[k] || 0) + 1; return (stub[k] || (() => new Promise(() => {})))(...a); } }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "li", displayName: "李工", roles: ["consultant"] }, logout: async () => {} }),
}));
const { ApiError } = await import("../api.js");
const { OutputPage, InputPage, SurveyFull } = await import("./ProjectPages.jsx");
const { default: ScopeAsks } = await import("../components/ScopeAsks.jsx");
const { default: Overview } = await import("./Overview.jsx");
const { default: Chat } = await import("./Chat.jsx");
const { default: StrictCards } = await import("../components/StrictCards.jsx");
const { ClientAck } = await import("../components/ClientAck.jsx");
const { default: MeetingTabs } = await import("../components/MeetingTabs.jsx");
const { default: Survey } = await import("../components/Survey.jsx");
const { default: Sidebar } = await import("../components/Sidebar.jsx");
const { default: AdvisorDrawer } = await import("../components/AdvisorDrawer.jsx");
const { DeliverableHome } = await import("../App.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/project/BANK-A") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => {});
  return el;
}
beforeEach(() => { for (const k in calls) delete calls[k]; });
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const click = (node) => act(async () => { node.click(); });
const byText = (c, t, sel = "button") => [...c.querySelectorAll(sel)].find((b) => b.textContent.includes(t));
const fail = (status = 500) => async () => { throw new ApiError(status, "boom"); };
const PROJECT = { code: "BANK-A", industry: "银行", service: "等保差距分析", phase_name: "调研", phase: 1, tier: "standard", week: 2, next_milestone: "M2",
  deliverables: [{ code: "D1", title: "合同核对", status: "review" }, { code: "D2", title: "调研包", status: "drafting" }], confirmations: [], depth: "full" };
const FAILED = "这部分没取到";

test("输出页：outputs / gateSigns 失败显示“这部分没取到 · 重试”，不当成没有待签", async () => {
  stub.project = async () => PROJECT;
  stub.outputs = fail();
  stub.gateSigns = fail();
  const c = await render(<OutputPage code="BANK-A" />);
  const alerts = [...c.querySelectorAll('[role="alert"]')].map((x) => x.textContent);
  expect(alerts.some((t) => t.includes("按阶段的交付清单") && t.includes(FAILED))).toBe(true);
  expect(alerts.some((t) => t.includes("待签署的关口") && t.includes(FAILED))).toBe(true);
  stub.outputs = async () => ({ stages: [], closeout: [] });
  const before = calls.outputs;
  await click(byText(c, "重试"));
  expect(calls.outputs).toBe(before + 1);
  expect(c.textContent).not.toContain("按阶段的交付清单：这部分没取到");
});

test("输入页：回收记录取数失败时显示重试，而不是“还没有收到资料”", async () => {
  stub.project = async () => PROJECT;
  stub.evidences = fail();
  stub.intake = async () => ({ card: null, gate1: { missing: [] } });
  stub.surveyPacks = async () => [];
  stub.selfevalPacks = async () => [];
  stub.d2Pack = async () => ({ error: "未发布" });
  const c = await render(<InputPage code="BANK-A" />);
  expect(c.textContent).toContain(`回收记录：${FAILED}`);
  expect(c.textContent).not.toContain("还没有收到资料或纪要");
});

test("交付管理 › 变更：客户要求取数失败显示重试（需求页已删，issue 924）", async () => {
  stub.project = async () => PROJECT;
  stub.customizations = fail();
  stub.changeOrders = async () => ({ items: [] });
  stub.revisionInstructions = async () => ({ items: [] });
  stub.decisions = async () => ({ items: [] });
  stub.minutes = async () => ({});
  stub.intake = async () => ({ card: null });
  const c = await render(<ScopeAsks code="BANK-A" />);
  expect(c.textContent).toContain(`客户要求：${FAILED}`);
  expect(byText(c, "重试")).toBeTruthy();
});

test("驾驶舱：全景取数失败显示重试", async () => {
  stub.project = async () => PROJECT;
  stub.panorama = fail();
  stub.members = async () => [];
  stub.kbLine = async () => null;
  stub.kbPrecheck = async () => null;
  stub.health = async () => ({});
  const c = await render(<Overview code="BANK-A" />);
  expect(c.textContent).toContain(`关口与待办全景：${FAILED}`);
});

test("驾驶舱待办（useCockpit）：任务箱失败在“待你做”显示重试而非“没有待你做的事”", async () => {
  stub.project = async () => PROJECT;
  stub.outputs = async () => ({ stages: [], closeout: [] });
  stub.gateSigns = async () => ({ gates: [] });
  stub.myTasks = fail();
  const c = await render(<OutputPage code="BANK-A" />);
  const todo = c.querySelector('[aria-label="待你做"]');
  expect(todo.textContent).toContain(`待办：${FAILED}`);
  expect(todo.textContent).not.toContain("这一页没有待你做的事");
});

test("严格档摘要卡：同意记录取不到时不显示“没有有效的客户书面同意”", async () => {
  stub.consents = fail();
  stub.summaryCards = async () => [];
  stub.members = async () => [];
  const c = await render(<StrictCards code="GRID-B" />);
  expect(c.textContent).toContain(`客户书面同意记录：${FAILED}`);
  expect(c.textContent).not.toContain("没有有效的客户书面同意");
});

test("客户确认记录：失败时不整块消失，给重试", async () => {
  stub.clientAcks = fail();
  const c = await render(<ClientAck code="BANK-A" dcode="D4" />);
  expect(c.textContent).toContain(`客户确认记录：${FAILED}`);
  stub.clientAcks = async () => ({ applies: true, acks: [], signed: false, confirmed: false });
  await click(byText(c, "重试"));
  expect(c.textContent).not.toContain(FAILED);
});

test("会议页：加载失败显示错误与重试", async () => {
  stub.meetings = fail();
  const c = await render(<MeetingTabs code="BANK-A" kind="kickoff" title="启动会" />);
  expect(c.textContent).toContain(`启动会：${FAILED}`);
  expect(byText(c, "重试")).toBeTruthy();
});

test("调研助手：已回传调研包取数失败显示重试", async () => {
  stub.surveyPacks = fail();
  stub.d2Pack = async () => ({ error: "未发布" });
  stub.surveyAgenda = async () => null;
  const c = await render(<Survey code="BANK-A" tier="standard" />);
  expect(c.textContent).toContain(`已回传的调研包：${FAILED}`);
});

test("调研助手全屏：有应用内历史时返回上一页，不固定回输入页", async () => {
  stub.project = async () => PROJECT;
  stub.surveyPacks = async () => [];
  stub.d2Pack = async () => ({ error: "未发布" });
  stub.surveyAgenda = async () => null;
  function Where() { return <div data-testid="where">{useLocation().pathname}</div>; }
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/project/BANK-A/deliverables/D2", "/project/BANK-A/survey"]} initialIndex={1}>
      <Routes><Route path="/project/:code/survey" element={<><SurveyFull code="BANK-A" /><Where /></>} />
        <Route path="*" element={<Where />} /></Routes></MemoryRouter>);
  });
  await act(async () => {});
  await click(el.querySelector("a.sub"));
  expect(el.querySelector('[data-testid="where"]').textContent).toBe("/project/BANK-A/deliverables/D2");
});

test("项目 404：主区给“回我的项目”，左栏回全局导航", async () => {
  stub.project = fail(404);
  stub.myTasks = async () => ({ tasks: [] });
  stub.health = async () => ({ status: "ok", checks: {} });
  const c = await render(<><Sidebar /><OutputPage code="NOPE-X" /></>, "/project/NOPE-X/docs");
  expect(c.textContent).toContain("项目不存在或你不是成员");
  expect(byText(c, "回我的项目", "a").getAttribute("href")).toBe("/projects");
  expect(c.querySelector('nav[aria-label="项目导航"]')).toBeNull();
  expect(c.querySelector('nav[aria-label="交付导航"]')).toBeTruthy();
});

test("顾问对话：项目取数失败给错误态与返回，不显示空对话页", async () => {
  stub.project = fail(500);
  stub.conversations = async () => [];
  const c = await render(<Chat code="BANK-A" />, "/chat/BANK-A?from=%2Fproject%2FBANK-A%2Fdocs");
  expect(c.textContent).toContain("加载失败");
  expect(c.textContent).not.toContain("还没有对话");
  expect(c.querySelector('a[href="/project/BANK-A/docs"]').textContent).toBe("返回");
});

test("顾问对话：项目 404 给“回我的项目”", async () => {
  stub.project = fail(404);
  stub.conversations = fail(404);
  const c = await render(<Chat code="BANK-A" />, "/chat/BANK-A");
  expect(c.textContent).toContain("项目不存在或你不是成员");
  expect(c.textContent).not.toContain("还没有对话");
});

test("顾问对话：对话列表取不到给重试，不说“还没有对话”", async () => {
  stub.project = async () => PROJECT;
  stub.conversations = fail();
  const c = await render(<Chat code="BANK-A" />, "/chat/BANK-A");
  expect(c.textContent).toContain(`对话列表：${FAILED}`);
  expect(c.textContent).not.toContain("还没有对话");
});

test("顾问对话“收回抽屉”：回来源页并带上“打开抽屉”标记；来源不是本项目时回驾驶舱", async () => {
  stub.project = async () => PROJECT;
  stub.conversations = async () => [];
  const c = await render(<Chat code="BANK-A" />, "/chat/BANK-A?from=%2Fproject%2FBANK-A%2Fdeliverables%2FD2");
  expect(byText(c, "收回抽屉", "a").getAttribute("href")).toBe("/project/BANK-A/deliverables/D2");
  act(() => root.unmount()); el.remove();
  const c2 = await render(<Chat code="BANK-A" />, "/chat/BANK-A?from=%2Fproject%2FOTHER%2Fdocs");
  expect(byText(c2, "收回抽屉", "a").getAttribute("href")).toBe("/project/BANK-A");
});

test("回到来源页时带 openAdvisor 状态，顾问抽屉自动打开", async () => {
  stub.myTasks = async () => ({ tasks: [], kinds: {} });
  stub.conversations = async () => [];
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[{ pathname: "/project/BANK-A/docs", state: { openAdvisor: true } }]}><AdvisorDrawer code="BANK-A" /></MemoryRouter>);
  });
  await act(async () => {});
  expect(el.querySelector('[aria-label="待我处理"], .tabs')).toBeTruthy();
  expect(el.textContent).toContain("当前页");
});

function Where() { return <div data-testid="where">{useLocation().pathname}</div>; }
async function renderHome() {
  return render(<Routes><Route path="/project/:code/output" element={<DeliverableHome />} /><Route path="*" element={<Where />} /></Routes>,
    "/project/BANK-A/output");
}

test("DeliverableHome：顾问优先打开 drafting 的交付件", async () => {
  stub.project = async () => PROJECT;
  stub.members = async () => [{ username: "li", project_role: "member" }];
  const c = await renderHome();
  expect(c.querySelector('[data-testid="where"]').textContent).toBe("/project/BANK-A/deliverables/D2");
});

test("DeliverableHome：项目经理优先打开待签署的", async () => {
  stub.project = async () => PROJECT;
  stub.members = async () => [{ username: "li", project_role: "manager" }];
  const c = await renderHome();
  expect(c.querySelector('[data-testid="where"]').textContent).toBe("/project/BANK-A/deliverables/D1");
});

test("DeliverableHome：没有交付件时留在 /output 给空态，不跳 /projects", async () => {
  stub.project = async () => ({ ...PROJECT, deliverables: [] });
  stub.members = async () => [];
  const c = await renderHome();
  expect(c.textContent).toContain("这个项目还没有交付件");
  expect(c.querySelector('[data-testid="where"]')).toBeNull();
});

test("DeliverableHome：取项目失败留在 /output 显示错误与重试；404 给回我的项目", async () => {
  stub.project = fail(500);
  stub.members = async () => [];
  const c = await renderHome();
  expect(c.textContent).toContain("加载失败");
  expect(byText(c, "重试")).toBeTruthy();
  expect(c.querySelector('[data-testid="where"]')).toBeNull();
  act(() => root.unmount()); el.remove();
  stub.project = fail(404);
  const c2 = await renderHome();
  expect(c2.textContent).toContain("项目不存在或你不是成员");
});
