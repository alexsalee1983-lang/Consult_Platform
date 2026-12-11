// 六期 #1147：立项三页（合同 / 团队 / 预检）替换占位页；预检与取舍卡从驾驶舱搬到 立项 › 预检，驾驶舱只留摘要。接口打桩，只用虚拟客户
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
  useAuth: () => ({ status: "ok", user: { username: "pm1", displayName: "林舟", roles: ["consultant"] }, logout: async () => {} }),
}));
const { ApiError } = await import("../api.js");
const { LOADING_TEXT } = await import("../components/common.jsx");
const { ContractPage, TeamPage, PrecheckPage, SIGN_CHAIN } = await import("./InitPages.jsx");
const { default: Overview } = await import("./Overview.jsx");
const { InputPage } = await import("./ProjectPages.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/project/BANK-A") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const btn = (c, t) => [...c.querySelectorAll("button")].find((b) => b.textContent === t);
const PROJECT = { code: "BANK-A", industry: "银行", service: "SOC 建设咨询", phase_name: "启动", phase: 0, tier: "standard", week: 1,
  next_milestone: "启动会", depth: "standard", deliverables: [], confirmations: [] };
const PRE = {
  defined: true, product: "SOC", industry: "银行", jurisdiction: "CN", writable_rate: 75, need_by: "2027-01-10", need_by_note: "起草日前",
  counts: { writable: 3, weak: 0, blocked: 1 }, intake_link: "/kb/intake",
  chapters: [{ chapter: "SOC.事件响应", status: "blocked", label: "不能写" }, { chapter: "SOC.监测", status: "writable", label: "可写" }],
  gaps: [{ key: "g1", layer: "模板", chapters: ["SOC.事件响应"], pushed: false, state: "pending", state_label: "未推入", route_label: "", need_by: null }],
  pushed: 0, snapshot: { id: 7, date: "2026-12-01", label: "S-20261201" },
  tradeoff: { blocked: 1, expected_by: null, undated: 1, late: false, question: "本项目 1 章知识不能写，是否等补齐再写这几章？",
    options: [{ key: "wait", label: "等补齐", hint: "" }, { key: "go", label: "先开工", hint: "" }], to: "业务负责人", cc: "项目经理", note: "只给取舍，不拦立项" },
  decision: { state: "pending", notes: [{ by: "pm1", text: "第 3 章可延后" }], allowed_actions: ["note"] },
};

test("立项 › 预检：可写率、逐章、本项目缺口；项目经理能生成补齐、补充意见，不能替业务负责人决定", async () => {
  stub.project = async () => PROJECT;
  stub.kbPrecheck = async () => PRE;
  const fill = vi.fn(async () => ({ ...PRE, pushed: 1, gaps: [{ ...PRE.gaps[0], pushed: true, state: "open", state_label: "补齐中" }] }));
  stub.kbPrecheckFill = fill;
  const note = vi.fn(async () => ({}));
  stub.kbTradeoffNote = note;
  const c = await render(<PrecheckPage code="BANK-A" />, "/project/BANK-A/p0-kb");
  expect(c.querySelector("h1").textContent).toContain("预检");
  expect(c.querySelector('[aria-label="立项快照"]').textContent).toBe(" · 立项快照 S-20261201");   // K3：立项当日知识快照号
  expect(c.querySelector('[aria-label="逐章可写"]').textContent).toContain("事件响应");
  expect(c.querySelector('[aria-label="逐章可写"]').textContent).not.toContain("SOC.");   // 不显示内部前缀
  expect(c.querySelector('[aria-label="本项目缺口"]').textContent).toContain("未推入");
  const tr = c.querySelector('[aria-label="知识取舍"]');
  expect(tr.textContent).toContain("1 章不能写");
  expect(tr.textContent).toContain("由业务负责人决定");
  expect(btn(c, "先开工")).toBeUndefined();
  expect(tr.textContent).toContain("项目经理 pm1 补充：第 3 章可延后");
  const inp = c.querySelector('input[aria-label="补充意见"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(inp, "先写第 2 章");
    inp.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { btn(c, "补充意见").click(); await new Promise((r) => setTimeout(r, 0)); });
  expect(note).toHaveBeenCalledWith("BANK-A", "先写第 2 章");
  await act(async () => { btn(c, "生成补齐").click(); await new Promise((r) => setTimeout(r, 0)); });
  expect(fill).toHaveBeenCalledWith("BANK-A");
  expect(c.querySelector('[aria-label="本项目缺口"]').textContent).toContain("补齐中");
  expect(btn(c, "生成补齐")).toBeUndefined();
});

test("立项 › 预检：业务负责人可直接决定；取数失败给重试", async () => {
  stub.project = async () => PROJECT;
  stub.kbPrecheck = async () => ({ ...PRE, decision: { state: "pending", notes: [], allowed_actions: ["decide"] } });
  const decide = vi.fn(async () => ({}));
  stub.kbTradeoffDecide = decide;
  const c = await render(<PrecheckPage code="BANK-A" />);
  await act(async () => { btn(c, "等补齐").click(); await new Promise((r) => setTimeout(r, 0)); });
  expect(decide).toHaveBeenCalledWith("BANK-A", "wait");
  act(() => root.unmount()); el.remove();
  stub.kbPrecheck = async () => { throw new ApiError(500, "boom"); };
  const d = await render(<PrecheckPage code="BANK-A" />);
  expect(d.textContent).toContain("知识预检");
  expect(btn(d, "重试")).toBeTruthy();
});

test("驾驶舱只留预检摘要：没有生成补齐、决定按钮与意见框，链到 立项 › 预检", async () => {
  stub.project = async () => PROJECT;
  stub.kbPrecheck = async () => ({ ...PRE, decision: { state: "pending", notes: [], allowed_actions: ["decide", "note"] } });
  stub.kbLine = async () => ({ rate: 75 });
  stub.members = async () => [];
  stub.health = async () => ({});
  const c = await render(<Overview code="BANK-A" />);
  const sum = c.querySelector('[aria-label="知识取舍"]');
  expect(sum.textContent).toContain("是否等补齐待业务负责人决定");
  expect(sum.querySelector('a[href="/project/BANK-A/p0-kb"]')).toBeTruthy();
  expect(btn(c, "生成补齐")).toBeUndefined();
  expect(btn(c, "等补齐")).toBeUndefined();
  expect(c.querySelector('input[aria-label="补充意见"]')).toBeNull();
});

test("立项 › 团队：成员与角色、评审链、客户接口人只读（不显示联系方式），维护链到团队与转交", async () => {
  stub.project = async () => PROJECT;
  stub.members = async () => [{ username: "pm1", display_name: "林舟", project_role: "manager" }, { username: "c1", display_name: "许晴", project_role: "member" }];
  stub.keyPersons = async () => ({ manager: true, persons: [{ id: 1, role: "日常接口人", name: "接口人甲", contact: "分机 0000", signer: true, status: "active", status_name: "在任", can_edit: true }] });
  const c = await render(<TeamPage code="BANK-A" />, "/project/BANK-A/p0-team");
  const us = c.querySelector('[aria-label="我方团队"]');
  expect(us.textContent).toContain("林舟");
  expect(us.textContent).toContain("项目经理");
  expect(us.textContent).toContain(SIGN_CHAIN.join(" → "));
  const cu = c.querySelector('[aria-label="客户接口人"]');
  expect(cu.textContent).toContain("接口人甲");
  expect(cu.textContent).toContain("授权书签字人");
  expect(cu.textContent).not.toContain("分机");
  expect(c.querySelectorAll("input").length).toBe(0);   // 只读：增删改在交付设置
  expect(c.querySelector('a[href="/project/BANK-A/settings?tab=team"]')).toBeTruthy();
});

test("立项 › 团队：成员取数失败给重试，不当成没有成员", async () => {
  stub.project = async () => PROJECT;
  stub.members = async () => { throw new ApiError(500, "boom"); };
  stub.keyPersons = async () => ({ persons: [] });
  const c = await render(<TeamPage code="BANK-A" />);
  expect(c.querySelector('[aria-label="我方团队"]').textContent).toContain("项目成员");
  expect(btn(c, "重试")).toBeTruthy();
});

test("立项 › 合同：要点卡与范围怎么改，链到计划与人日、变更登记册", async () => {
  stub.project = async () => PROJECT;
  stub.intake = async () => ({ intake: true, tier: "standard", is_manager: true, fields: [{ key: "goal", name: "目标", drives: "D1" }],
    states: { verified: "已核对", unstated: "合同未写明" }, basis_kinds: { contract: "合同" }, versions: [], history: [],
    card: { version: 1, status: "checked", fields: { goal: { value: "建立安全运营体系", state: "verified", source: "合同" } } },
    ledger: [{ kind: "annex3", name: "附件三合同条款", required: true, current: null }], gate1: { missing: [] },
    early_start: { days: 3, approved: false, contract_signed: true, overdue: false, escalate_days: 30 } });
  stub.projectProfile = async () => ({ fields: [], missing: [] });
  const c = await render(<ContractPage code="BANK-A" />, "/project/BANK-A/p0-contract");
  expect(c.querySelector("h1").textContent).toContain("合同");
  expect(c.querySelector('[aria-label="合同要点卡"]')).toBeTruthy();   // 要点卡与授权台账在这里维护
  const scope = c.querySelector('[aria-label="范围怎么改"]');
  expect(scope.querySelector('a[href="/project/BANK-A/plan"]')).toBeTruthy();
  expect(scope.querySelector('a[href="/project/BANK-A/change"]')).toBeTruthy();
});

// #1200（#1092 走查 #11～#13）：立项三页加载与失败三态
test("立项 › 团队：成员、接口人请求中显示加载，不是空白表格", async () => {
  stub.project = async () => PROJECT;
  const c = await render(<TeamPage code="BANK-A" />);
  expect(c.querySelector('[aria-label="我方团队"]').textContent).toContain(LOADING_TEXT);
  expect(c.querySelector('[aria-label="客户接口人"]').textContent).toContain(LOADING_TEXT);
});

test("立项 › 合同：要点卡请求中显示加载；项目画像取数失败明示并给重试，不整块消失", async () => {
  stub.project = async () => PROJECT;
  stub.projectProfile = async () => { throw new ApiError(500, "boom"); };
  const c = await render(<ContractPage code="BANK-A" />);
  expect(c.textContent).toContain(`合同要点${LOADING_TEXT}`);
  expect(c.textContent).toContain("项目画像：这部分没取到");
  expect(btn(c, "重试")).toBeTruthy();
});

test("立项 › 预检：请求中用公共加载提示", async () => {
  stub.project = async () => PROJECT;
  const c = await render(<PrecheckPage code="BANK-A" />);
  expect(c.textContent).toContain(`知识预检${LOADING_TEXT}`);
  expect(c.textContent).not.toContain("读取知识预检…");
});

test("现场访谈 › 准备 第 1 层只看合同摘要，维护链到 立项 › 合同", async () => {
  stub.project = async () => PROJECT;
  stub.evidences = async () => [];
  stub.surveyPacks = async () => [];
  stub.selfevalPacks = async () => [];
  stub.d2Pack = async () => ({ error: "未发布" });
  stub.intake = async () => ({ intake: true, card: null, fields: [], gate1: { missing: [] } });
  const c = await render(<InputPage code="BANK-A" />, "/project/BANK-A/n2-prep");
  const st = c.querySelector('section[aria-label="第 1 层 · 合同"]');
  expect(st.querySelector('a[href="/project/BANK-A/p0-contract"]')).toBeTruthy();
  expect(c.querySelector('[aria-label="合同要点卡"]')).toBeNull();
});
