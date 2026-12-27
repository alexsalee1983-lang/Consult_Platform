// 六期 #1147 立项三页；issue 2013（总成 9.2）并入项目全景：合同 → 视图“合同包”，预检 → 视图“知识准备度”，团队只读摘要 + 交付设置维护。
// 旧地址 p0-contract / p0-team / p0-kb 兼容跳转并埋点。接口打桩，只用虚拟客户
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
const { default: KbPrecheck } = await import("../components/KbPrecheck.jsx");
const { default: Intake } = await import("../components/Intake.jsx");
const { default: ProjectProfile } = await import("../components/ProjectProfile.jsx");
const { TeamSummary } = await import("./ProjectFactsPage.jsx");
const { legacyAction, legacyOnsite, LEGACY_SEGS } = await import("../onsiteLegacy.js");
const { STEP_SEGS } = await import("../App.jsx");
const { default: Overview } = await import("./Overview.jsx");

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
const click = async (b) => { await act(async () => { b.click(); }); await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const PROJECT = { code: "BANK-A", industry: "银行", service: "SOC 建设咨询", phase_name: "启动", phase: 0, tier: "standard", week: 1,
  next_milestone: "启动会", depth: "standard", deliverables: [], confirmations: [] };
const PRE = {
  defined: true, product: "SOC", industry: "银行", jurisdiction: "CN", writable_rate: 75, need_by: "2027-01-10", need_by_note: "起草日前",
  counts: { writable: 3, weak: 0, blocked: 1 }, intake_link: "/kb/intake",
  chapters: [{ chapter: "SOC.事件响应", status: "blocked", label: "不能写" }, { chapter: "SOC.监测", status: "writable", label: "可写" }],
  gaps: [{ key: "g1", layer: "模板", chapters: ["SOC.事件响应"], pushed: false, state: "pending", state_label: "未推入", route_label: "", need_by: null }],
  pushed: 0, snapshot: { id: 7, date: "2026-12-01", label: "S-20261201" },
  tradeoff: { blocked: 1, expected_by: null, undated: 1, late: false, question: "本项目 1 章知识不能写，是否等补齐再写这几章？",
    options: [{ key: "wait", label: "等补齐", hint: "" }, { key: "go", label: "不等，按勉强写", hint: "" }], to: "业务负责人", cc: "项目经理", note: "只给取舍，不拦立项" },
  decision: { state: "pending", notes: [{ by: "pm1", text: "第 3 章可延后" }], allowed_actions: ["note"] },
};

test("项目全景 › 知识准备度：可写率、逐章、本项目缺口；项目经理能生成补齐、补充意见，不能替业务负责人决定", async () => {
  stub.project = async () => PROJECT;
  stub.kbPrecheck = async () => PRE;
  const fill = vi.fn(async () => ({ ...PRE, pushed: 1, gaps: [{ ...PRE.gaps[0], pushed: true, state: "open", state_label: "补齐中" }] }));
  stub.kbPrecheckFill = fill;
  const note = vi.fn(async () => ({}));
  stub.kbTradeoffNote = note;
  const c = await render(<KbPrecheck code="BANK-A" />, "/project/BANK-A/p0-facts?view=kb");
  expect(c.querySelector('[aria-label="立项快照"]').textContent).toBe(" · 立项快照 S-20261201");   // K3：立项当日知识快照号
  expect(c.querySelector('[aria-label="逐章可写"]').textContent).toContain("事件响应");
  expect(c.querySelector('[aria-label="逐章可写"]').textContent).not.toContain("SOC.");   // 不显示内部前缀
  // issue 1362（54-v4 f-p-kb）：逐章五列与四卡
  const ths = [...c.querySelectorAll('[aria-label="逐章可写"] th')].map((t) => t.textContent);
  expect(ths).toEqual(["交付件 · 章节", "状态", "缺什么", "哪天要用", "补齐方式"]);
  const r1 = [...c.querySelectorAll('[aria-label="逐章可写"] tbody tr')][0].textContent;
  expect(r1).toContain("无知识");
  expect(r1).toContain("模板");
  expect(r1).toContain("01-10");
  expect(r1).toContain("待生成补齐计划");
  const cards = [...c.querySelectorAll('[aria-label="预检四卡"] .cap')].map((t) => t.textContent);
  expect(cards).toEqual(["可写章节", "短板", "无知识", "最早要用"]);
  expect(c.querySelector('[aria-label="预检四卡"]').textContent).toContain("共 4 章");
  const tr = c.querySelector('[aria-label="知识取舍"]');
  expect(tr.textContent).toContain("1 章不能写");
  expect(tr.textContent).toContain("由业务负责人决定");
  expect(btn(c, "不等，按勉强写")).toBeUndefined();
  expect(tr.textContent).toContain("项目经理 pm1 补充：第 3 章可延后");
  const inp = c.querySelector('input[aria-label="补充意见"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(inp, "先写第 2 章");
    inp.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { btn(c, "补充意见").click(); await new Promise((r) => setTimeout(r, 0)); });
  expect(note).toHaveBeenCalledWith("BANK-A", "先写第 2 章");
  await act(async () => { btn(c, "生成补齐计划").click(); await new Promise((r) => setTimeout(r, 0)); });
  expect(fill).toHaveBeenCalledWith("BANK-A");
  expect(c.querySelector('[aria-label="逐章可写"]').textContent).toContain("补齐中");
  expect(btn(c, "生成补齐计划").disabled).toBe(true);
});

test("项目全景 › 知识准备度：补一句经验经投料箱进知识中心候选（来源项目 = 本项目）", async () => {
  stub.project = async () => PROJECT;
  stub.kbPrecheck = async () => PRE;
  const up = vi.fn(async () => ({ id: 42 }));
  stub.kbUpload = up;
  const c = await render(<KbPrecheck code="BANK-A" />, "/project/BANK-A/p0-facts?view=kb");
  expect(c.textContent).toContain("补一句经验（可选，进入知识中心候选）");
  expect(btn(c, "提交到知识中心候选").disabled).toBe(true);
  const ta = c.querySelector('textarea[aria-label="补一句经验"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "银行客户跨境传输多为境外母行报送");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await click(btn(c, "提交到知识中心候选"));
  expect(up).toHaveBeenCalledTimes(1);
  const [file, opts] = up.mock.calls[0];
  expect(opts).toEqual({ project: "BANK-A" });
  expect(file.name).toBe("经验-BANK-A.txt");
  expect(file.size).toBe(new TextEncoder().encode("银行客户跨境传输多为境外母行报送").length);
  expect(c.querySelector('[role="status"]').textContent).toContain("投料编号 42");
});

test("项目全景 › 知识准备度：业务负责人可直接决定；取数失败给重试", async () => {
  stub.project = async () => PROJECT;
  stub.kbPrecheck = async () => ({ ...PRE, decision: { state: "pending", notes: [], allowed_actions: ["decide"] } });
  const decide = vi.fn(async () => ({}));
  stub.kbTradeoffDecide = decide;
  const c = await render(<KbPrecheck code="BANK-A" />);
  await act(async () => { btn(c, "等补齐").click(); await new Promise((r) => setTimeout(r, 0)); });
  expect(decide).toHaveBeenCalledWith("BANK-A", "wait");
  act(() => root.unmount()); el.remove();
  stub.kbPrecheck = async () => { throw new ApiError(500, "boom"); };
  const d = await render(<KbPrecheck code="BANK-A" />);
  expect(d.textContent).toContain("知识预检");
  expect(btn(d, "重试")).toBeTruthy();
});

test("驾驶舱只留预检摘要：没有生成补齐、决定按钮与意见框，链到 项目全景 › 知识准备度", async () => {
  stub.project = async () => PROJECT;
  stub.kbPrecheck = async () => ({ ...PRE, decision: { state: "pending", notes: [], allowed_actions: ["decide", "note"] } });
  stub.kbLine = async () => ({ rate: 75 });
  stub.members = async () => [];
  stub.health = async () => ({});
  const c = await render(<Overview code="BANK-A" />);
  const sum = c.querySelector('[aria-label="知识取舍"]');
  expect(sum.textContent).toContain("是否等补齐待业务负责人决定");
  expect(sum.querySelector('a[href="/project/BANK-A/p0-facts?view=kb"]')).toBeTruthy();
  expect(btn(c, "生成补齐")).toBeUndefined();
  expect(btn(c, "生成补齐计划")).toBeUndefined();
  expect(btn(c, "等补齐")).toBeUndefined();
  expect(c.querySelector('input[aria-label="补充意见"]')).toBeNull();
});

test("AC-settings-16 项目全景 › 团队摘要：只读成员表（与驾驶舱同读成员表），无编辑控件，维护链到 交付设置 › 团队与转交", async () => {
  const ms = [{ username: "pm1", display_name: "林舟", project_role: "manager" }, { username: "c1", display_name: "许晴", project_role: "member" }];
  const c = await render(<TeamSummary code="BANK-A" members={ms} />);
  const box = c.querySelector('[aria-label="团队摘要"]');
  expect(box.querySelectorAll("li").length).toBe(2);
  expect(box.textContent).toContain("林舟");
  expect(box.textContent).toContain("项目经理");
  expect(box.textContent).toContain("许晴");
  expect(c.querySelectorAll("input, textarea, select").length).toBe(0);
  expect(c.querySelector('a[href="/project/BANK-A/settings?tab=team"]').textContent).toContain("维护");
});

test("项目全景 › 合同包：已核对要点卡默认只列前 7 项，“显示其余 N 项”展开（54-v4 p0-contract，issue 1362）", async () => {
  stub.project = async () => PROJECT;
  const keys = Array.from({ length: 10 }, (_, i) => `k${i}`);
  stub.intake = async () => ({ intake: true, tier: "standard", is_manager: true, fields: keys.map((k) => ({ key: k, name: `要点${k}`, drives: "D1" })),
    states: { verified: "已核对" }, basis_kinds: { contract: "合同" }, versions: [], history: [],
    card: { version: 1, status: "checked", fields: Object.fromEntries(keys.map((k) => [k, { value: `值${k}`, state: "verified", source: "" }])) },
    ledger: [], gate1: { missing: [] }, early_start: { days: 3, approved: false, contract_signed: true, overdue: false, escalate_days: 30 } });
  stub.projectProfile = async () => ({ fields: [], missing: [] });
  const c = await render(<Intake code="BANK-A" step={0} />, "/project/BANK-A/p0-facts?view=contract");
  expect(c.querySelectorAll(".in-kv-tile").length).toBe(7);
  await click(btn(c, "显示其余 3 项"));
  expect(c.querySelectorAll(".in-kv-tile").length).toBe(10);
  expect(btn(c, "收起")).toBeTruthy();
});

// #1200（#1092 走查 #11～#13）：加载与失败三态（合同包、知识准备度视图沿用原组件）
test("项目全景 › 合同包：要点卡请求中显示加载；项目画像取数失败明示并给重试，不整块消失", async () => {
  stub.projectProfile = async () => { throw new ApiError(500, "boom"); };
  const c = await render(<><Intake code="BANK-A" step={0} /><ProjectProfile code="BANK-A" /></>);
  expect(c.textContent).toContain(`合同要点${LOADING_TEXT}`);
  expect(c.textContent).toContain("项目画像：这部分没取到");
  expect(btn(c, "重试")).toBeTruthy();
});

test("项目全景 › 知识准备度：请求中用公共加载提示", async () => {
  const c = await render(<KbPrecheck code="BANK-A" />);
  expect(c.textContent).toContain(`知识预检${LOADING_TEXT}`);
  expect(c.textContent).not.toContain("读取知识预检…");
});

// issue 2013（总成 9.2 / F.12）：立项三页旧地址兼容跳转一个基线，命中记一次埋点；左栏立项只剩项目全景，不留双入口
test("issue 2013：旧地址 p0-contract / p0-team / p0-kb 跳到项目全景视图或团队与转交，新建项目参数带过去", () => {
  expect(legacyOnsite("BANK-A", "p0-contract", "")).toBe("/project/BANK-A/p0-facts?view=contract");
  expect(legacyOnsite("BANK-A", "p0-contract", "?new=1")).toBe("/project/BANK-A/p0-facts?view=contract&new=1");
  expect(legacyOnsite("BANK-A", "p0-contract", "?tab=base")).toBe("/project/BANK-A/p0-facts?view=contract");
  expect(legacyOnsite("BANK-A", "p0-team", "?tab=cu")).toBe("/project/BANK-A/settings?tab=team");
  expect(legacyOnsite("BANK-A", "p0-kb", "")).toBe("/project/BANK-A/p0-facts?view=kb");
  expect(["p0-contract", "p0-team", "p0-kb"].map((s) => legacyAction(s, ""))).toEqual(["legacy.p0-contract", "legacy.p0-team", "legacy.p0-kb"]);
  for (const s of ["p0-contract", "p0-team", "p0-kb"]) {
    expect(LEGACY_SEGS).toContain(s);
    expect(STEP_SEGS).toContain(s);   // 进路由表才能兼容跳转，否则落 404
  }
});

