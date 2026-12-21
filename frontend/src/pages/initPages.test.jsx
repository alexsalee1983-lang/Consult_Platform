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
const { ContractLock, ContractPage, TeamPage, PrecheckPage, SIGN_CHAIN, DUTY } = await import("./InitPages.jsx");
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
const tabs = (c) => [...c.querySelectorAll('[role="tab"]')].map((b) => b.textContent);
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

test("立项 › 预检：补一句经验经投料箱进知识中心候选（来源项目 = 本项目）", async () => {
  stub.project = async () => PROJECT;
  stub.kbPrecheck = async () => PRE;
  const up = vi.fn(async () => ({ id: 42 }));
  stub.kbUpload = up;
  const c = await render(<PrecheckPage code="BANK-A" />, "/project/BANK-A/p0-kb");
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
  expect(btn(c, "生成补齐计划")).toBeUndefined();
  expect(btn(c, "等补齐")).toBeUndefined();
  expect(c.querySelector('input[aria-label="补充意见"]')).toBeNull();
});

test("AC-settings-16 立项 › 团队（54 v4）：我方团队 ｜ 客户接口人（通讯录）两页签；分工列；接口人只读（不显示联系方式），维护链到团队与转交", async () => {
  stub.project = async () => PROJECT;
  stub.members = async () => [{ username: "pm1", display_name: "林舟", project_role: "manager" }, { username: "c1", display_name: "许晴", project_role: "member" }];
  stub.keyPersons = async () => ({ manager: true, persons: [{ id: 1, role: "日常接口人", name: "接口人甲", contact: "分机 0000", signer: true, status: "active", status_name: "在任", can_edit: true }] });
  const c = await render(<TeamPage code="BANK-A" />, "/project/BANK-A/p0-team");
  expect(tabs(c)).toEqual(["我方团队", "客户接口人（通讯录）"]);
  const us = c.querySelector('[aria-label="我方团队"]');
  expect(us.textContent).toContain("林舟");
  expect(us.textContent).toContain("项目经理");
  expect(us.textContent).toContain("分工");
  expect(us.textContent).toContain(DUTY.manager);
  expect(us.textContent).toContain(DUTY.member);
  expect(us.textContent).toContain(SIGN_CHAIN.join(" → "));
  expect(c.querySelector('[aria-label="客户接口人"]')).toBeNull();
  await click([...c.querySelectorAll('[role="tab"]')][1]);
  const cu = c.querySelector('[aria-label="客户接口人"]');
  expect(cu.textContent).toContain("平台用途");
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

test("立项 › 合同：已核对要点卡默认只列前 7 项，“显示其余 N 项”展开（54-v4 p0-contract，issue 1362）", async () => {
  stub.project = async () => PROJECT;
  const keys = Array.from({ length: 10 }, (_, i) => `k${i}`);
  stub.intake = async () => ({ intake: true, tier: "standard", is_manager: true, fields: keys.map((k) => ({ key: k, name: `要点${k}`, drives: "D1" })),
    states: { verified: "已核对" }, basis_kinds: { contract: "合同" }, versions: [], history: [],
    card: { version: 1, status: "checked", fields: Object.fromEntries(keys.map((k) => [k, { value: `值${k}`, state: "verified", source: "" }])) },
    ledger: [], gate1: { missing: [] }, early_start: { days: 3, approved: false, contract_signed: true, overdue: false, escalate_days: 30 } });
  stub.projectProfile = async () => ({ fields: [], missing: [] });
  const c = await render(<ContractPage code="BANK-A" />, "/project/BANK-A/p0-contract");
  expect(c.querySelectorAll(".in-kv-tile").length).toBe(7);
  await click(btn(c, "显示其余 3 项"));
  expect(c.querySelectorAll(".in-kv-tile").length).toBe(10);
  expect(btn(c, "收起")).toBeTruthy();
});

test("立项 › 合同（54 v4）：要点卡 ｜ 范围基线两页签；范围基线表（条目 / 来源 / 锁定），范围怎么改链到计划、变更登记册", async () => {
  stub.project = async () => PROJECT;
  stub.intake = async () => ({ intake: true, tier: "standard", is_manager: true, fields: [{ key: "goal", name: "目标", drives: "D1" }],
    states: { verified: "已核对", unstated: "合同未写明" }, basis_kinds: { contract: "合同" }, versions: [], history: [],
    card: { version: 1, status: "checked", locked_at: "2027-01-06T02:00:00Z", locked_by: "pm1",
      fields: { goal: { value: "建立安全运营体系", state: "verified", source: "合同" } } },
    ledger: [{ kind: "annex3", name: "附件三合同条款", required: true, current: null }], gate1: { missing: [] },
    early_start: { days: 3, approved: false, contract_signed: true, overdue: false, escalate_days: 30 } });
  stub.projectProfile = async () => ({ fields: [], missing: [] });
  const c = await render(<ContractPage code="BANK-A" />, "/project/BANK-A/p0-contract");
  expect(c.querySelector("h1").textContent).toContain("合同");
  expect(tabs(c)).toEqual(["要点卡", "范围基线"]);
  expect(c.querySelector('[aria-label="合同要点卡"]')).toBeTruthy();   // 要点卡与授权台账在这里维护
  expect(c.querySelector('[aria-label="范围基线"]')).toBeNull();
  await click([...c.querySelectorAll('[role="tab"]')][1]);
  const bl = c.querySelector('[aria-label="范围基线"]');
  expect(bl.textContent).toContain("目标");
  expect(bl.textContent).toContain("建立安全运营体系");
  expect(bl.textContent).toContain("合同");
  expect(bl.textContent).toContain("已锁定");   // issue 1345：项目经理核对完成并锁定
  expect(c.querySelector('[aria-label="合同要点卡"]')).toBeNull();
  const scope = c.querySelector('[aria-label="范围怎么改"]');
  expect(scope.querySelector('a[href="/project/BANK-A/plan"]')).toBeTruthy();
  expect(scope.querySelector('a[href="/project/BANK-A/change"]')).toBeTruthy();
});

// #1200（#1092 走查 #11～#13）：立项三页加载与失败三态
test("立项 › 团队：成员、接口人请求中显示加载，不是空白表格", async () => {
  stub.project = async () => PROJECT;
  const c = await render(<TeamPage code="BANK-A" />);
  expect(c.querySelector('[aria-label="我方团队"]').textContent).toContain(LOADING_TEXT);
  await click([...c.querySelectorAll('[role="tab"]')][1]);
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

test("立项 › 合同 › 范围基线：关口 1 未齐是草案，逐条显示要点状态；地址 ?tab=base 直达", async () => {
  stub.project = async () => PROJECT;
  stub.intake = async () => ({ intake: true, tier: "standard", is_manager: true,
    fields: [{ key: "scope", name: "范围", drives: "" }, { key: "amount", name: "合同金额", drives: "" }],
    states: { verified: "已核对", clarify: "待与客户澄清" }, basis_kinds: {}, versions: [], history: [],
    card: { version: 2, status: "draft", fields: { scope: { value: "总行 + 2 家分行", state: "clarify", source: "建议书" }, amount: { value: "保密", state: "verified" } } },
    ledger: [], gate1: { missing: ["启动会确认单"] } });
  const c = await render(<ContractPage code="BANK-A" />, "/project/BANK-A/p0-contract?tab=base");
  const bl = c.querySelector('[aria-label="范围基线"]');
  expect(bl.textContent).toContain("草案");
  expect(bl.textContent).toContain("待与客户澄清");
  expect(bl.textContent).toContain("总行 + 2 家分行");
  expect(bl.textContent).not.toContain("合同金额");   // 只列定范围的条目
});

// issue 1345（54 v4 f-p-contract）：不一致，需要你定（三选项）+ 核对完成并锁定
test("立项 › 合同：合同与应答书、售前纪要不一致逐项定，都定了才能锁定；锁定后显示范围基线版本", async () => {
  const calls = [];
  const row = (choice) => ({ key: "period", name: "周期", choice, sources: [
    { basis_kind: "contract", basis_name: "合同", version: 3, value: "12 周" },
    { basis_kind: "proposal", basis_name: "建议书", version: 1, value: "10 周" },
    { basis_kind: "presales", basis_name: "售前沟通纪要", version: 2, value: "" }] });
  const base = { intake: true, is_manager: true, decision_choices: { contract: "以合同为准", include: "纳入范围", client: "交客户在启动会上确认" },
    card: { version: 3, status: "checked", locked_at: null, fields: {} } };
  stub.intake = async () => ({ ...base, inconsistencies: [row("")] });
  stub.decideContract = async (...a) => { calls.push(["decide", ...a]); return { ...base, inconsistencies: [row(a[2])] }; };
  stub.lockContract = async (...a) => { calls.push(["lock", ...a]);
    return { ...base, card: { ...base.card, locked_at: "2027-01-06T02:00:00Z" }, inconsistencies: [row("contract")] }; };
  const c = await render(<ContractLock code="BANK-A" />);
  const box = c.querySelector('[aria-label="不一致，需要你定"]');
  expect(box.textContent).toContain("合同：12 周");
  expect(box.textContent).toContain("建议书：10 周");
  expect(box.textContent).toContain("售前沟通纪要：未提及");
  expect([...box.querySelectorAll("button")].map((b) => b.textContent)).toEqual(["以合同为准", "纳入范围", "交客户在启动会上确认"]);
  const lock = [...c.querySelectorAll("button")].find((b) => b.textContent === "核对完成并锁定");
  expect(lock.disabled).toBe(true);
  await click([...box.querySelectorAll("button")][0]);
  expect(calls).toEqual([["decide", "BANK-A", "period", "contract"]]);
  expect(c.querySelector('[aria-pressed="true"]').textContent).toBe("以合同为准");
  const lock2 = [...c.querySelectorAll("button")].find((b) => b.textContent === "核对完成并锁定");
  expect(lock2.disabled).toBe(false);
  await click(lock2);
  expect(calls[1]).toEqual(["lock", "BANK-A"]);
  expect(c.textContent).toContain("已锁定为范围基线 v3");
});
