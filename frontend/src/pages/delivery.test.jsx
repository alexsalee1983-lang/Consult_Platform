// 六期 A171：项目栏“项目管理”——交付管理一页四页签、交付设置三页签、驾驶舱 ⑧ 交付管理三页签只读（v4 自检断言转前端测试）。
// 接口一律打桩，只用虚拟客户（BANK-A）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { BANNED } from "../delivery.js";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "u1", roles: ["consultant"] } }) }));
const { DeliveryManagePage, DeliverySettingsPage } = await import("./Delivery.jsx");
const { default: DeliveryBrief } = await import("../components/DeliveryBrief.jsx");
const { default: ProjectRail } = await import("../components/ProjectRail.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const PROJECT = { code: "BANK-A", service: "安全运营中心建设", industry: "银行", tier: "standard", phase: 1, phase_name: "调研",
  week: 3, next_milestone: "现状访谈", deliverables: [{ code: "D1", title: "现状差距分析", status: "drafting" }], confirmations: [] };
const PM = {
  plan: { start: "2027-01-04", today: "2027-01-20", week: 3, phase: "启动", source: "启动会回流",
    milestones: [{ stage: "启动", planned: "2027-01-17", predicted: "2027-02-03", slip_days: 17, status: "late", reason: "启动阶段落后" }],
    finish: { planned: "2027-01-17", predicted: "2027-02-03" } },
  issues: { items: [{ kind: "issue", text: "问题升级路径待定" }, { kind: "risk", text: "出境自评估报告未回收" }], counts: { issue: 1, risk: 1 } },
  change_orders: { items: [{ id: 1, request: "加一次培训（虚拟）", source: "启动会回流", status_name: "候选，待项目经理确认" }], counts: { candidate: 1 }, note: "人提交客户" },
  chase: { contact: "张工（虚拟）", items: [], counts: {} },
  summary: { late: true, finish: { planned: "2027-01-17", predicted: "2027-02-03" }, issues: 1, risks: 1, change_candidates: 1, chase_overdue: 0, chase_total: 0 },
};
const base = () => {
  stub.project = async () => PROJECT;
  stub.pm = async () => PM;
  stub.changeOrders = async () => ({ items: [{ id: 1, reg_code: "BG-01", request: "加一次培训（虚拟）", kind_name: "范围", source: "启动会回流", status: "draft", status_name: "待项目经理确认", verdict: "", affects: [] }], summary: { baseline: 1, conclusion: "已生效变更累计工期 +0 天" } });
  stub.pmWeekly = async () => ({ text: "BANK-A 项目周报", note: "草稿" });
  stub.outputs = async () => ({ stages: [], closeout: [] });
  stub.gateSigns = async () => ({ gates: [] });
  stub.members = async () => [{ username: "u1", display_name: "经理甲", project_role: "manager" }];
  stub.intake = async () => ({ card: { fields: { payments: { value: "启动 30% · 中期 40% · 验收 30%" } } } });
};
const MANAGE = (path) => render(<Routes>{["docs", "plan", "change", "exc"].map((s) => (
  <Route key={s} path={`/project/:code/${s}`} element={<DeliveryManagePage code="BANK-A" />} />))}</Routes>, path);

test("AC-docs-01 交付管理一页四页签，页签在面包屑下；按路径定当前页签", async () => {
  base();
  const c = await MANAGE("/project/BANK-A/plan");
  const crumb = c.querySelector('[aria-label="面包屑"]');
  expect(crumb.textContent).toBe("BANK-A › 交付管理");
  const tabs = c.querySelector('nav[aria-label="交付管理页签"]');
  expect(crumb.nextElementSibling).toBe(tabs);
  expect([...tabs.querySelectorAll("a")].map((a) => [a.getAttribute("href"), a.textContent])).toEqual([
    ["/project/BANK-A/docs", "交付件"], ["/project/BANK-A/plan", "计划"], ["/project/BANK-A/change", "变更"], ["/project/BANK-A/exc", "异常处理"]]);
  expect(tabs.querySelector("a.on").textContent).toBe("计划");
  expect(c.querySelector("svg[aria-label='甘特图']")).toBeTruthy();
  expect(c.textContent).not.toContain("加一次培训");     // 变更单在“变更”页签
  expect(c.textContent).not.toMatch(BANNED);
});

test("交付管理 › 变更：变更单与问题风险；› 交付件：交付件总表", async () => {
  base();
  let c = await MANAGE("/project/BANK-A/change");
  expect(c.querySelector('nav[aria-label="交付管理页签"] a.on').textContent).toBe("变更");
  expect(c.textContent).toContain("加一次培训（虚拟）");
  expect(c.querySelector('section[aria-label="变更登记册"] table[aria-label="变更登记表"]')).toBeTruthy();   // issue 1229：一份登记表
  expect(c.textContent).not.toContain("变更单候选");
  expect(c.textContent).toContain("出境自评估报告未回收");
  expect(c.querySelector("[aria-label='关口预测时间线']")).toBeNull();
  act(() => root.unmount()); el.remove();
  c = await MANAGE("/project/BANK-A/docs");
  expect(c.querySelector('table[aria-label="交付件总表"] a[href="/project/BANK-A/n1-mat?d=D1"]')).toBeTruthy();
  expect(c.textContent).not.toMatch(/D1～D8/);
});

test("issue 2475 变更页签页头“登记变更”只给项目经理：无 manage 不渲染，有则渲染", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, allowed_actions: [] });
  let c = await MANAGE("/project/BANK-A/change");
  const head = () => [...c.querySelectorAll("button")].filter((b) => b.textContent === "登记变更" && b.classList.contains("sm"));
  expect(c.textContent).toContain("加一次培训（虚拟）");
  expect(head()).toHaveLength(0);
  act(() => root.unmount()); el.remove();
  stub.project = async () => ({ ...PROJECT, allowed_actions: ["manage"] });
  c = await MANAGE("/project/BANK-A/change");
  expect(head()).toHaveLength(1);
});

test("工作项 1087：变更页内标题为变更登记册；异常处理页文案对齐 54-v4，不再指路收尾", async () => {
  base();
  let c = await MANAGE("/project/BANK-A/change");
  expect(c.querySelector("h1").textContent).toBe("交付管理 · 安全运营中心建设");   // issue 2033：v10 四页签同一标题
  expect([...c.querySelectorAll("h3")].map((h) => h.textContent)).toContain("变更登记册");
  act(() => root.unmount()); el.remove();
  c = await MANAGE("/project/BANK-A/exc");
  expect(c.querySelector("h1").textContent).toBe("交付管理 · 安全运营中心建设");
  expect(c.textContent).toContain("不按计划走时在这里处置；每一步留痕");
  expect(c.textContent).not.toContain("验收保留期、归档与处置在");
});

test("AC-settings-01 交付设置三页签：团队与转交（主数据唯一维护处）/ 定制只列与默认不同的项 / 对外格式", async () => {
  base();
  stub.lookupUsers = async () => [];
  stub.customizations = async () => ({ items: [
    { id: 1, code: "C-1", kind_name: "访谈场次上限", text: "20 场", source_name: "合同", status: "active", reason: "按合同上限", decided_by: "经理甲" },
    { id: 2, code: "C-2", kind_name: "旧项", text: "已被覆盖", status: "active", superseded: true },
    { id: 3, code: "C-3", kind_name: "待定项", text: "待确认", status: "pending_pm" }] });
  const S = (q) => render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, `/project/BANK-A/settings${q}`);
  let c = await S("");
  expect(c.querySelector('[aria-label="面包屑"]').textContent).toBe("BANK-A › 交付设置");
  expect(c.textContent).toContain("团队与转交（主数据唯一维护处）· 定制（只显示与默认不同的项）· 对外格式");   // #1087 54-v4 副标题
  const tabs = c.querySelector('nav[aria-label="交付设置页签"]');
  expect([...tabs.querySelectorAll("a")].map((a) => a.textContent)).toEqual(["团队与转交", "定制", "对外格式"]);
  expect(tabs.querySelector("a.on").textContent).toBe("团队与转交");
  expect(c.textContent).toContain("唯一维护处");
  act(() => root.unmount()); el.remove();
  c = await S("?tab=custom");
  const t = c.querySelector('[aria-label="与默认不同的项"]');
  expect(t.textContent).toContain("20 场");
  expect(t.textContent).not.toContain("已被覆盖");
  expect(t.textContent).not.toContain("待确认");
  expect(c.textContent).toContain("1 项待确认");
  const add = [...c.querySelectorAll("a")].find((x) => x.textContent.includes("新增定制"));   // 六期 2009：v10 对照，新增定制入口走变更登记
  expect(add && add.getAttribute("href")).toContain("/project/BANK-A/change");
  act(() => root.unmount()); el.remove();
  c = await S("?tab=fmt");
  expect(c.querySelector('nav[aria-label="交付设置页签"] a.on').textContent).toBe("对外格式");
  expect(c.textContent).toContain("报告模板");
  expect(c.textContent).not.toMatch(BANNED);
});

test("AC-settings-17 交付设置：带 new=1 时顶部提示下一步加成员", async () => {
  base();
  stub.lookupUsers = async () => [];
  const c = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?new=1");
  expect(c.querySelector('[aria-label="立项后下一步"]')?.textContent).toContain("立项完成");
});

test("AC-settings-17 交付设置：从左栏或普通路由进入（无 new=1）不出立项提示；切页签后提示消失", async () => {
  base();
  stub.lookupUsers = async () => [];
  const S = (q) => render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, `/project/BANK-A/settings${q}`);
  for (const q of ["", "?tab=team", "?tab=custom", "?tab=fmt", "?new=0", "?new=true"]) {
    const c = await S(q);
    expect(c.querySelector('[aria-label="面包屑"]')).toBeTruthy();
    expect(c.querySelector('[aria-label="立项后下一步"]')).toBeNull();
    expect(c.textContent).not.toContain("立项完成");
    act(() => root.unmount()); el.remove();
  }
  // 立项流程带 new=1 进来时页签链接不带 new，切页签即不再提示
  const c = await S("?new=1");
  expect(c.querySelector('[aria-label="立项后下一步"]')).toBeTruthy();
  const hrefs = [...c.querySelectorAll('nav[aria-label="交付设置页签"] a')].map((a) => a.getAttribute("href"));
  expect(hrefs.length).toBe(3);
  expect(hrefs.every((h) => !h.includes("new="))).toBe(true);
});

test("驾驶舱 ⑧ 交付管理：三页签摘要只读，“维护 →”去交付管理对应页", async () => {
  base();
  stub.intake = async () => ({ quote: { days: 96, text: "约 96 人日" }, card: { fields: { payments: { value: "启动 30%（关口① 后）· 中期 40%（关口②） · 验收 30%（关口③）" }, amount: { value: "48 万元" } } } });
  stub.changeOrders = async () => ({ items: [], summary: { days_effective: 0, days_pending: 6, baseline: 1 } });
  const c = await render(<DeliveryBrief code="BANK-A" />);
  const s = c.querySelector('section[aria-label="交付管理摘要"]');
  // #2012（总成 9.2 人日全部下线）：接口就算还带老的 quote / 人日数，计划页签也不出报价估算与累计人日线
  expect(s.querySelector(".kpi")).toBeNull();
  expect(s.querySelector('[aria-label="累计人日"]')).toBeNull();
  expect(s.textContent).not.toContain("人日");
  expect(s.querySelector("h3").textContent).toBe("交付管理");   // issue 2033：v10 区块标题
  const tabs = [...s.querySelectorAll('[aria-label="交付管理小页签"] button')];
  expect(tabs.map((b) => b.textContent)).toEqual(["计划", "商务与付款", "风险与变更"]);
  expect(s.querySelector('a[href="/project/BANK-A/plan"]').textContent).toBe("→ 维护");
  // 驾驶舱无编辑控件
  expect(s.querySelectorAll("input, textarea, select, [contenteditable]").length).toBe(0);
  expect([...s.querySelectorAll("button")].every((b) => b.closest('[aria-label="交付管理小页签"]'))).toBe(true);
  await act(async () => tabs[1].click());
  // issue 1223：商务按付款节点逐行（项 / 挂在 / 状态），合同金额立项后只读
  const rows = [...s.querySelectorAll("tbody tr")].map((r) => [...r.cells].slice(0, 2).map((x) => x.textContent));
  expect(rows).toEqual([["合同金额", "48 万元 · 立项后只读"], ["启动 30%", "关口① 后"], ["中期 40%", "关口②"], ["验收 30%", "关口③"]]);
  expect(s.textContent).toContain("只读");
  expect(s.querySelector('a[href="/project/BANK-A/change"]').textContent).toBe("→ 维护");
  await act(async () => tabs[2].click());
  expect(s.textContent).toContain("出境自评估报告未回收");
  expect(s.textContent).toContain("变更单候选 1");
  expect(s.textContent).not.toMatch(BANNED);
});

test("项目栏：项目管理组下两项——交付管理（四页签任一页都亮）、交付设置", async () => {
  base();
  stub.panorama = async () => ({ nodes: [], edges: [] });
  const c = await render(<Routes><Route path="/project/:code/*" element={<ProjectRail code="BANK-A" />} /></Routes>, "/project/BANK-A/exc");
  const g = c.querySelector('[aria-label="项目管理"]');
  expect([...g.querySelectorAll("a")].map((a) => [a.getAttribute("href"), a.textContent])).toEqual([
    ["/project/BANK-A/docs", "交付管理1"], ["/project/BANK-A/settings", "交付设置"]]);   // issue 1223 角标 = 变更待判定（base 里 1 条）
  expect(g.querySelector("a.on").textContent).toBe("交付管理1");
});

// 六期 #1149 D15：异常处理加“记录结论异议”——存为该交付件的客户意见卡（走机密级检测、严格保护占位符、审计不记原文）
function typeIn(node, text) {
  const proto = node.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  act(() => {
    Object.getOwnPropertyDescriptor(proto, "value").set.call(node, text);
    node.dispatchEvent(new Event("input", { bubbles: true }));
  });
}

test("工作项1149 D15 异常处理：记录结论异议存为差距分析报告的客户意见卡，带处理级别", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, deliverables: [...PROJECT.deliverables, { code: "D4", title: "现状差距分析", status: "review" }] });
  stub.clientFeedback = vi.fn(async () => ({ items: [{ id: 9 }] }));
  const c = await MANAGE("/project/BANK-A/exc");
  const sec = c.querySelector('[aria-label="结论异议"]');
  expect(sec.textContent).toContain("记录结论异议");
  expect(sec.textContent).not.toMatch(BANNED);
  await act(async () => { [...sec.querySelectorAll("button")].find((b) => b.textContent.includes("记录结论异议")).click(); });
  const form = c.querySelector('[aria-label="结论异议表"]');
  expect(form.querySelector('select[aria-label="涉及交付件"]').value).toBe("D4");
  expect(form.textContent).toContain("差距分析、符合性初判、整改建议");
  const send = [...form.querySelectorAll("button")].find((b) => b.textContent === "记为客户意见");
  expect(send.disabled).toBe(true);
  typeIn(form.querySelector('[aria-label="涉及结论"]'), "差距项 G-07 分类分级未覆盖非结构化数据");
  typeIn(form.querySelector('[aria-label="客户说法"]'), "已有文件柜分级标签（虚拟）");
  typeIn(form.querySelector('[aria-label="补充证据"]'), "客户将补标签台账截图");
  await act(async () => { [...form.querySelectorAll("button")].find((b) => b.textContent.includes("第 2 级")).click(); });
  await act(async () => { send.click(); });
  expect(stub.clientFeedback).toHaveBeenCalledTimes(1);
  const [code, dcode, items] = stub.clientFeedback.mock.calls[0];
  expect([code, dcode, items.length, items[0].section]).toEqual(["BANK-A", "D4", 1, null]);
  expect(items[0].text).toContain("第 2 级 专家复核");
  expect(items[0].text).toContain("涉及结论：差距项 G-07");
  expect(items[0].text).toContain("客户说法：已有文件柜分级标签（虚拟）");
  expect(items[0].text).toContain("补充证据：客户将补标签台账截图");
  expect(c.querySelector('[aria-label="结论异议"]').textContent).toContain("已记为客户意见");
});

test("工作项1149 D17 对外格式并入密级标注与术语口径", async () => {
  base();
  stub.clientTemplate = async () => ({ storage: true, template: null, strict: false, level: "密级：敏感 · 仅限 BANK-A 项目使用",
    terms: { term: 2, number: 1, sample: ["SOC 值班组", "告警平台"] } });
  const c = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?tab=fmt");
  const t = c.querySelector('[aria-label="对外格式"]');
  expect(t.textContent).toContain("密级标注");
  expect(t.textContent).toContain("密级：敏感 · 仅限 BANK-A 项目使用");
  expect(t.textContent).toContain("术语与口径");
  expect(t.textContent).toContain("术语 2 条、关键数字 1 条");
  expect(t.textContent).toContain("SOC 值班组");
  expect(t.textContent).not.toContain("密级标注、交付语言随后续工作项上线");
  expect(t.textContent).not.toMatch(BANNED);
});

// #1200（#1092 走查 #14）：模板信息取数失败明示，兜底文案不能像已确认的事实
test("AC-settings-03 对外格式：模板信息取数失败给重试，不显示兜底文案", async () => {
  base();
  stub.clientTemplate = async () => { throw new Error("boom"); };
  const c = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?tab=fmt");
  const t = c.querySelector('[aria-label="对外格式"]');
  expect(t.textContent).toContain("这部分没取到");
  expect(t.querySelector("button").textContent).toBe("重试");
  expect(t.textContent).not.toContain("按数据档位自动标注");
  expect(t.textContent).not.toContain("从启动包、调研事实清单自动建");
});

// D15（54-v4 异常处理页顶）：三个发起按钮并排——发起暂停 / 中止、登记客户换人、记录结论异议
test("AC-docs-14 D15 异常处理页顶三个发起按钮：暂停 / 中止定位到结项清单，换人去团队与转交，结论异议直接展开表单", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, deliverables: [...PROJECT.deliverables, { code: "D4", title: "现状差距分析", status: "review" }] });
  const c = await MANAGE("/project/BANK-A/exc");
  const bar = c.querySelector('[aria-label="异常发起"]');
  expect([...bar.querySelectorAll("button, a")].map((b) => b.textContent)).toEqual(
    ["发起暂停 / 中止", "→ 登记客户换人", "记录结论异议"]);
  expect(bar.querySelector("a").getAttribute("href")).toBe("/project/BANK-A/settings?tab=team");
  expect(c.querySelector('[aria-label="结论异议表"]')).toBeNull();
  await act(async () => { [...bar.querySelectorAll("button")].find((b) => b.textContent === "记录结论异议").click(); });
  expect(c.querySelector('[aria-label="结论异议表"]')).not.toBeNull();
  await act(async () => { [...bar.querySelectorAll("button")].find((b) => b.textContent === "发起暂停 / 中止").click(); });
  expect(bar.textContent).toContain("只有本项目项目经理能发起暂停 / 中止");
});

test("AC-docs-15 issue 1229 异常处理：本项目当前异常（迟签自动触发、Agent 不可用）在上，五种规则收进说明", async () => {
  base();
  stub.pm = async () => ({ ...PM, chase: { contact: "赵工（虚拟）", counts: { total: 2, overdue: 1 }, items: [
    { kind: "签字", what: "客户数据授权书签回", due: "2027-01-05", overdue: true, source: "授权台账", contact: "赵工（虚拟）" },
    { kind: "资料", what: "资产清单", due: "2027-01-03", overdue: true, source: "启动会回流" }] } });
  stub.health = async () => ({ status: "ok", checks: { llm: "down: HTTP 503" } });
  const c = await MANAGE("/project/BANK-A/exc");
  const cur = c.querySelector('[aria-label="本项目当前异常"]');
  expect(cur.textContent).toContain("客户数据授权书签回");
  expect(cur.textContent).toContain("迟签");
  expect(cur.textContent).toContain("自动触发");
  expect(cur.textContent).toContain("资产清单");            // issue 2033（60-v10 当前异常）：回收逾期也列一行，去向“我的任务 · 五灯客户”
  expect(cur.textContent).toContain("Agent 不可用");
  const auto = c.querySelector('[aria-label="自动触发"]');
  expect(auto.textContent).toContain("关口拒签 / 迟签");
  expect(auto.textContent).toContain("迟签 1");
  expect(auto.textContent).toContain("不可用");
  expect(c.querySelector("details summary").textContent).toContain("五种情况的处理规则");
  expect(c.textContent).not.toMatch(BANNED);
});

test("AC-docs-04 issue 1229 异常处理：没有异常时显示“当前无异常”", async () => {
  base();
  stub.health = async () => ({ status: "ok", checks: { llm: "ok" } });
  const c = await MANAGE("/project/BANK-A/exc");
  expect(c.querySelector('[aria-label="本项目当前异常"]').textContent).toContain("当前无异常");
  expect(c.querySelector('[aria-label="自动触发"]').textContent).toContain("正常");
});

test("AC-settings-13 issue 1229 定制：默认值列、恢复默认（撤回留痕）、数据档位行、继承自", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, allowed_actions: ["manage"] });
  stub.customizations = async () => ({ items: [
    { id: 1, code: "C-1", kind_name: "访谈场次上限", text: "20 场", source_name: "合同", layer: "项目级", status: "active", reason: "按合同上限", decided_by: "经理甲" },
    { id: 4, code: "C-4", kind_name: "一次性改写", text: "本章用客户叫法", source_name: "编辑器", status: "used", one_time: true }] });
  const calls = [];
  stub.withdrawCustomization = async (code, id) => { calls.push([code, id]); return {}; };
  const c = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?tab=custom");
  const t = c.querySelector('[aria-label="与默认不同的项"]');
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["项", "公司默认", "本项目", "理由", "改动人"]);
  expect(t.textContent).toContain("产品默认");
  const btns = [...t.querySelectorAll("button")].filter((b) => b.textContent === "恢复默认");
  expect(btns.length).toBe(1);                         // 一次性且已用过的不能恢复
  await act(async () => btns[0].click());
  expect(calls).toEqual([["BANK-A", 1]]);
  expect(c.querySelector('[aria-label="数据档位"]').textContent).toContain("标准保护");
  const inh = c.querySelector('[aria-label="继承自"]');
  expect(inh.textContent).toContain("公司模板");
  expect(inh.textContent).toContain("产品级流程模板");
  expect(c.textContent).not.toMatch(BANNED);
});

test("AC-settings-13 issue 1229 定制：只读成员不显示恢复默认", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, allowed_actions: [] });
  stub.customizations = async () => ({ items: [
    { id: 1, code: "C-1", kind_name: "访谈场次上限", text: "20 场", source_name: "合同", status: "active" }] });
  const c = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?tab=custom");
  expect(c.querySelector('[aria-label="与默认不同的项"]').textContent).toContain("20 场");
  expect([...c.querySelectorAll("button")].some((b) => b.textContent === "恢复默认")).toBe(false);
});

test("issue 1229 对外格式：交付语言有值，不再写“随后续工作项上线”", async () => {
  base();
  stub.clientTemplate = async () => ({ storage: true, template: null, strict: false, level: "内部资料", terms: null });
  const c = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?tab=fmt");
  const rows = [...c.querySelectorAll('[aria-label="对外格式"] tr')].map((r) => r.textContent);
  expect(rows.some((r) => r.startsWith("交付语言中文"))).toBe(true);
  expect(c.textContent).not.toContain("随后续工作项上线");
});

test("issue 1229 驾驶舱 ⑧ 风险与变更页签：维护去变更，另有异常处理链接到 exc", async () => {
  base();
  const c = await render(<DeliveryBrief code="BANK-A" />);
  const s = c.querySelector('section[aria-label="交付管理摘要"]');
  await act(async () => [...s.querySelectorAll('[aria-label="交付管理小页签"] button')][2].click());
  expect(s.querySelector('a[href="/project/BANK-A/change"]').textContent).toBe("→ 维护");
  expect(s.querySelector('a[href="/project/BANK-A/exc"]').textContent).toBe("→ 异常处理");
});

test("issue 1229 交付件：总表（视图 / 四态 / 当前版本 / 客户手里 / 下一步，issue 1373 按 54-v4 改列名）+ 对外文件，旧按阶段列表下线，阶段包导出保留", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, deliverables: [{ code: "D1", title: "现状差距分析", status: "signed", revision: 4 },
    { code: "D2", title: "调研事实清单", status: "review", revision: 2 }] });
  stub.outputs = async () => ({ stages: [{ stage: "调研", deliverables: [{ code: "D1", components: [{ id: "a", name: "报告", format: "docx", default: true }] }] }], closeout: [] });
  stub.clientAcks = async (code, d) => (d === "D1" ? { applies: true, confirmed: false, acks: [] } : { applies: false, acks: [] });
  stub.clientFiles = async () => ({ kinds: [{ kind: "weekly", name: "周报", format: "docx" }], exports: [{ kind: "weekly", version: 2, at: "2027-01-10T08:00:00" }] });
  const c = await MANAGE("/project/BANK-A/docs");
  const sub = c.querySelector('nav[aria-label="交付件页签"]');
  expect([...sub.querySelectorAll("a")].map((a) => [a.getAttribute("href"), a.textContent])).toEqual([
    ["/project/BANK-A/docs?dc=list", "交付件总表"], ["/project/BANK-A/docs?dc=ledger", "资料台账"]]);
  const t = c.querySelector('table[aria-label="交付件总表"]');
  // issue 2033（60-v10）：补 所在节点 / 起草 / 复核 / 签署，“客户手里”改称“外发 / 签回”
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["交付件", "所在节点", "起草", "复核", "签署", "视图", "状态", "当前版本", "外发 / 签回", "下一步"]);
  const rows = [...t.querySelectorAll("tbody tr")].map((r) => [...r.querySelectorAll("td")].map((x) => x.textContent));
  expect(rows).toEqual([["现状差距分析", "启动材料", "—", "经理甲", "—", "Word", "客户确认中", "v4", "未发", "登记客户确认凭证"],
    ["调研事实清单", "调研准备", "—", "经理甲", "—", "—", "待签署", "v2", "—（内部）", "过质量门禁后签署"]]);
  const o = c.querySelector('table[aria-label="对外文件"]');
  expect(o.textContent).toContain("周报");
  expect(o.textContent).toContain("v2 · 2027-01-10");
  expect(c.querySelector('section[aria-label="交付件"]')).toBeNull();
  expect([...c.querySelectorAll("button")].some((b) => b.textContent === "导出阶段包 · 调研")).toBe(true);
  expect(c.textContent).not.toMatch(/D[1-8](?![0-9])/);
});

test("AC-docs-08 issue 1229 交付件 › 资料台账：只查不干活，清单项 / 提供人 / 状态 / 文件，逾期标出，关联页可跳", async () => {
  base();
  stub.materials = async () => ({ items: [
    { code: "R-07", name: "数据安全管理制度", provider: "风险部", status: "stored", status_name: "已入库", evidence_code: "E-3", note: "", overdue: false, due_on: "" },
    { code: "R-15", name: "第三方共享协议清单", provider: "风险部", status: "missing", status_name: "未提供", evidence_code: "", note: "", overdue: true, due_on: "2027-01-05" }],
    counts: {}, refusal: "" });
  const c = await MANAGE("/project/BANK-A/docs?dc=ledger");
  expect(c.querySelector('nav[aria-label="交付件页签"] a.on').textContent).toBe("资料台账");
  const t = c.querySelector('table[aria-label="资料台账"]');
  expect([...t.querySelectorAll("th")].map((x) => x.textContent)).toEqual(["清单项", "提供人", "状态", "文件"]);
  expect(t.textContent).toContain("R-07 数据安全管理制度");
  expect(t.textContent).toContain("E-3");
  expect(t.textContent).toContain("逾期 · 约定 2027-01-05");
  expect(c.querySelector('table[aria-label="交付件总表"]')).toBeNull();
  const hrefs = [...c.querySelectorAll('[aria-label="相关"] a')].map((a) => a.getAttribute("href"));
  expect(hrefs).toEqual(["/project/BANK-A/n2-run?tab=collect", "/project/BANK-A/p0-facts?view=contract", "/project/BANK-A/n1-meet",
    "/project/BANK-A/settings?tab=team", "/project/BANK-A/settings?tab=custom"]);
});

test("AC-docs-03 issue 1229 资料台账取数失败给重试", async () => {
  base();
  let n = 0;
  stub.materials = async () => { n += 1; throw new Error("HTTP 500"); };
  const c = await MANAGE("/project/BANK-A/docs?dc=ledger");
  const fail = c.querySelector('[role="alert"]');
  expect(fail.textContent).toContain("资料台账");
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "重试").click(); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(n).toBe(2);
});

test("AC-docs-09 issue 1333 计划（负责人 12-12 拍板 C）：调整计划在页签上方，两页签（主计划与周报 / 客户侧安排），主体是 W1～Wn 甘特 + 关口预测 / 问题与风险 / 工时", async () => {
  base();
  stub.planVersions = async () => ({ current: 2, adjust_days: 0, items: [{ version: 2, summary: "现场访谈延长 3 天", end_shift_days: 0, needs_client: false, change_order: null }] });
  const c = await MANAGE("/project/BANK-A/plan?pn=md");          // 旧的人日页签链接落到甘特
  const tabs = c.querySelector('nav[aria-label="计划页签"]');
  expect([...tabs.querySelectorAll("a")].map((a) => a.textContent)).toEqual(["主计划与周报", "客户侧安排"]);
  expect(c.querySelector('[aria-label="调整计划"]').textContent).toContain("计划 v2");
  const g = c.querySelector('svg[aria-label="甘特图"]');
  expect([...g.querySelectorAll("text")].map((t) => t.textContent).slice(0, 5)).toEqual(["节点", "W1", "W2", "W3", "W4"]);
  expect(g.querySelector('rect[data-stage="启动"]').getAttribute("fill")).toBe("var(--crim)");   // 落后标红
  const fc = c.querySelector('[aria-label="关口预测"]');
  expect(fc.textContent).toContain("启动：预计 2027-02-03");
  expect(fc.textContent).toContain("顺延 17 天");
  expect(c.querySelector('[aria-label="问题与风险"]').textContent).toContain("出境自评估报告未回收");
  expect(c.querySelector('[aria-label="工时"]').textContent).toContain("不统计");
  expect(c.querySelector('[aria-label="人日"]')).toBeNull();                 // 不展示工时明细表
  expect(c.querySelector('input[aria-label="本周人日"]')).toBeNull();
  expect(c.querySelector('[aria-label="人日偏差"]')).toBeNull();             // 偏差在 0.5 天内不出现
});

test("AC-docs-10 issue 1229 调整计划弹框：保存版本 +1，超合同工期回显已登记变更", async () => {
  base();
  const sent = [];
  stub.planVersions = async () => ({ current: 1, adjust_days: 0, items: [] });
  stub.adjustPlan = async (code, body) => { sent.push(body); return { version: 2, needs_client: true, change_order: { reg_code: "BG-03" } }; };
  const c = await MANAGE("/project/BANK-A/plan");
  const btn = [...c.querySelectorAll("button")].find((b) => b.textContent === "调整计划");
  await act(async () => btn.click());
  const dlg = c.querySelector('[role="dialog"]');
  expect(dlg.textContent).toContain("超合同工期 → 自动登记变更");
  const inp = dlg.querySelector('[aria-label="调整说明"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(inp, "推迟中期汇报会（虚拟）");
    inp.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => [...dlg.querySelectorAll("button")].find((b) => b.textContent.startsWith("保存")).click());
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(sent[0].summary).toBe("推迟中期汇报会（虚拟）");
  expect(c.textContent).toContain("已保存 v2");
  expect(c.textContent).toContain("BG-03");
});

test("issue 1229 客户侧安排：按角色 × 周，超负荷标出", async () => {
  base();
  stub.clientSchedule = async () => ({ weeks: ["2027-01-04", "2027-01-11"], overload_at: 3, note: "按访谈日程排开",
    rows: [{ role: "科技部", counts: [4, 0], overload: true }, { role: "风险部", counts: [0, 1], overload: false }] });
  const c = await MANAGE("/project/BANK-A/plan?pn=cust");
  const cs = c.querySelector('[aria-label="客户侧安排"]');
  expect(cs.textContent).toContain("科技部");
  expect(cs.textContent).toContain("超负荷");
  expect(cs.querySelectorAll("tbody tr").length).toBe(2);
});

test("issue 1229 异常处理：D4 迟签分级、生成提醒文本、登记拒签分流", async () => {
  base();
  stub.pm = async () => ({ ...PM, chase: { contact: "赵工（虚拟）", counts: {}, items: [
    { kind: "确认", code: "D4", what: "D4 差距分析报告 客户确认", due: "2027-01-05", late_days: 8, overdue: true, source: "客户确认记录", contact: "赵工（虚拟）" }] } });
  stub.health = async () => ({ status: "ok", checks: { llm: "ok" } });
  stub.signoffReminder = async () => ({ text: "您好：差距分析报告已发出，约定 2027-01-05 前签回" });
  const sent = [];
  stub.setSignoff = async (code, dcode, body) => { sent.push([dcode, body]); return { route_name: "范围问题 → 变更", change_order: { reg_code: "BG-04" } }; };
  const c = await MANAGE("/project/BANK-A/exc");
  const cur = c.querySelector('[aria-label="本项目当前异常"]');
  expect(cur.textContent).toContain("迟签 +8 天");
  expect(cur.textContent).toContain("亮黄灯");
  await act(async () => [...cur.querySelectorAll("button")].find((b) => b.textContent === "生成提醒文本").click());
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(cur.querySelector('textarea[aria-label="提醒文本"]').value).toContain("2027-01-05");
  await act(async () => [...cur.querySelectorAll("button")].find((b) => b.textContent === "登记拒签").click());
  const sel = cur.querySelector('select[aria-label="分流"]');
  await act(async () => { sel.value = "scope"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  const ta = cur.querySelector('textarea[aria-label="拒签原因"]');
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(ta, "增加两家子公司（虚拟）");
    ta.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => [...cur.querySelectorAll("button")].find((b) => b.textContent === "登记").click());
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(sent[0]).toEqual(["D4", { refused: true, route: "scope", reason: "增加两家子公司（虚拟）" }]);
});

test("AC-docs-09 issue 1376 客户会议表在计划页（54-v4 主计划含会议），定制页只留一行跳转", async () => {
  base();
  stub.planVersions = async () => ({ current: 1, adjust_days: 0, items: [] });
  stub.clientMeetings = async () => ({ can_edit: true, small_project: false, hint: "",
    items: [{ name: "启动会", date: "2027-01-06", arrangement: "default", reason: "" }] });
  let c = await MANAGE("/project/BANK-A/plan");
  const s = c.querySelector('section[aria-label="客户会议"]');
  expect(s.textContent).toContain("启动会");
  expect(s.textContent).toContain("01-06");
  act(() => root.unmount()); el.remove();
  stub.customizations = async () => ({ items: [] });
  c = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?tab=custom");
  expect(c.querySelector('section[aria-label="客户会议"]')).toBeNull();
  const a = [...c.querySelectorAll("a")].find((x) => x.textContent === "→ 客户会议表已移至计划页");
  expect(a.getAttribute("href")).toBe("/project/BANK-A/plan");
});

// ---- issue 1530 第 4 条：合同要求交周报的，在 交付设置 › 定制 里开“调研周报”交付件（默认关），开启后进交付件总表 ----
test("issue 1530 定制：项目经理可开调研周报（默认关）；开了不再出开关", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, allowed_actions: ["manage"] });
  stub.customizations = async () => ({ items: [] });
  const calls = [];
  stub.openResearchWeekly = async (code) => { calls.push(code); return {}; };
  const c = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?tab=custom");
  const w = c.querySelector('[aria-label="调研周报"]');
  expect(w.textContent).toContain("默认关");
  const btn = [...w.querySelectorAll("button")].find((b) => b.textContent === "开调研周报");
  await act(async () => btn.click());
  expect(calls).toEqual(["BANK-A"]);
  act(() => root.unmount()); el.remove();
  stub.customizations = async () => ({ items: [{ id: 9, code: "C-9", kind_name: "结构类", action: "open", section_title: "调研周报",
    text: "合同要求交周报：开“调研周报”交付件", source_name: "合同要求", status: "active" }] });
  const c2 = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?tab=custom");
  expect(c2.querySelector('[aria-label="与默认不同的项"]').textContent).toContain("调研周报");
  expect([...c2.querySelectorAll("button")].some((b) => b.textContent === "开调研周报")).toBe(false);
});

test("issue 1530 定制：只读成员不出开调研周报", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, allowed_actions: [] });
  stub.customizations = async () => ({ items: [] });
  const c = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?tab=custom");
  expect([...c.querySelectorAll("button")].some((b) => b.textContent === "开调研周报")).toBe(false);
});

test("issue 1530 交付件总表：调研周报默认不出现，开启后进总表，内容取每日进度摘要汇总", async () => {
  base();
  stub.clientFiles = async () => ({ kinds: [], exports: [] });
  stub.researchWeekly = async () => ({ on: false });
  const c = await MANAGE("/project/BANK-A/docs");
  expect(c.querySelector('table[aria-label="交付件总表"]').textContent).not.toContain("调研周报");
  act(() => root.unmount()); el.remove();
  stub.researchWeekly = async () => ({ on: true, week_start: "2027-01-18", week_end: "2027-01-24", sessions: 5,
    text: "本周进展（2027-01-18～2027-01-24）：场次 5 场；新追问 2" });
  const c2 = await MANAGE("/project/BANK-A/docs");
  const t = c2.querySelector('table[aria-label="交付件总表"]');
  const row = [...t.querySelectorAll("tbody tr")].find((r) => r.textContent.includes("调研周报"));
  expect(row.textContent).toContain("本周 5 场");
  expect(row.textContent).toContain("2027-01-18～2027-01-24");
  expect(row.querySelector("a").getAttribute("href")).toBe("/project/BANK-A/n2-run");
  expect(c2.querySelector('[aria-label="调研周报本周进展"]').textContent).toContain("场次 5 场");
});

// issue 1788（总成附录 F.10 AC-p59-onsite-ov-05）：取证覆盖率阈值在交付设置改，与默认不同时进“与默认不同的项”
test("AC-p59-onsite-ov-05：项目经理在交付设置把取证覆盖率阈值改为 60%；与默认不同的项出现该项，可恢复默认", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, allowed_actions: ["manage"] });
  let th = { key: "coverage_min", name: "取证覆盖率阈值", value: 0.8, default: 0.8, set_by: "" };
  stub.customizations = async () => ({ items: [], thresholds: [th] });
  const calls = [];
  stub.research = { setCoverage: async (code, v) => { calls.push([code, v]); th = { ...th, value: v, set_by: "经理甲" }; return { threshold: v }; } };
  const c = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?tab=custom");
  const diff = () => c.querySelector('[aria-label="与默认不同的项"]');
  expect(diff().textContent).toContain("本项目全部沿用产品默认");
  const box = c.querySelector('[aria-label="取证覆盖率阈值"]');
  const input = box.querySelector("input");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "60");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { [...box.querySelectorAll("button")].find((b) => b.textContent === "保存").click(); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(calls).toEqual([["BANK-A", 0.6]]);
  const t = diff();
  expect(t.textContent).toContain("取证覆盖率阈值");
  expect(t.textContent).toContain("60%");
  expect(t.textContent).toContain("默认 80%");
  expect(t.textContent).toContain("经理甲");
  await act(async () => { [...t.querySelectorAll("button")].find((b) => b.textContent === "恢复默认").click(); });
  expect(calls[1]).toEqual(["BANK-A", 0.8]);
});

test("AC-p59-onsite-ov-05：只读成员看得到与默认不同的阈值，但不能改", async () => {
  base();
  stub.project = async () => ({ ...PROJECT, allowed_actions: [] });
  stub.customizations = async () => ({ items: [], thresholds: [{ key: "coverage_min", name: "取证覆盖率阈值", value: 0.6, default: 0.8, set_by: "经理甲" }] });
  const c = await render(<Routes><Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, "/project/BANK-A/settings?tab=custom");
  expect(c.querySelector('[aria-label="与默认不同的项"]').textContent).toContain("60%");
  expect(c.querySelector('[aria-label="取证覆盖率阈值"]')).toBeNull();
  expect([...c.querySelectorAll("button")].some((b) => b.textContent === "恢复默认")).toBe(false);
});
