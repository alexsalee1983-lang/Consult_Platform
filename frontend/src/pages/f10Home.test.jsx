// 六期 issue 1797：总成附录 F.10 续——驾驶舱（`#home`）验收用例 AC-home-NN 转前端测试。
// 只补 pages.test.jsx / a157States.test.jsx / CockpitDesk.test.jsx 没覆盖的；已覆盖的见 PR 描述对照表。只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};   // 未填的接口一直挂起
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));

const { default: Overview } = await import("./Overview.jsx");
const { LOADING_TEXT } = await import("../components/common.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const PROJECT = {
  code: "BANK-A", service: "安全运营中心建设", industry: "银行", tier: "standard", depth: "standard", phase: 1, phase_name: "调研",
  week: 3, total_weeks: 12, retention_state: "active", deliverables: [], confirmations: [],
};
const fail = (status) => async () => { throw Object.assign(new Error("x"), { status }); };

test("AC-home-02 空态：新项目没有交付件、差距项、客户关键人，只有项目经理一人——各段写“还没有”和下一步，不当成出错", async () => {
  stub.project = async () => PROJECT;
  stub.health = async () => ({});
  stub.panorama = async () => ({ nodes: [], edges: [], current: 0 });
  stub.members = async () => [{ username: "u1", display_name: "经理甲", project_role: "manager" }];
  stub.gapJudgement = async () => ({ items: [], cards: [] });
  stub.keyPersons = async () => ({ persons: [] });
  const c = await render(<Overview code="BANK-A" />);
  expect(c.querySelector('section[aria-label="交付件状态"]').textContent).toContain("本项目还没有交付件");
  expect(c.querySelector('section[aria-label="关键发现"]').textContent).toContain("还没有差距项");
  expect(c.querySelector('section[aria-label="客户关键人"]').textContent).toContain("还没有登记");
  expect(c.querySelector('a[href="/project/BANK-A/settings"]').textContent).toContain("先添加项目成员");
  expect(c.textContent).not.toContain("这部分没取到");
  expect(c.textContent).not.toMatch(/undefined|NaN|null/);   // F.9 空值不出现 undefined / NaN / null
});

test("AC-home-03 加载：项目还没取到时只出加载提示，不渲染任何区块", async () => {
  const c = await render(<Overview code="BANK-A" />);
  expect(c.textContent).toContain(LOADING_TEXT);
  expect(c.querySelector("section")).toBeNull();
});

test("AC-home-05 无权限：非项目成员（接口 404）只看到“项目不存在或你不是成员”，不暗示项目存在", async () => {
  stub.project = fail(404);
  stub.health = async () => ({});
  const c = await render(<Overview code="BANK-A" />);
  const box = c.querySelector('[aria-label="项目不存在"]');
  expect(box.textContent).toContain("项目不存在或你不是成员");
  expect(box.querySelector('a[href="/projects"]')).toBeTruthy();
  expect(c.textContent).not.toContain("安全运营中心建设");
  expect(c.querySelector("section")).toBeNull();
});

test("AC-home-08 动作“健康维度”：每一维都是链接，跳到原因所在页（知识维跳知识中心）", async () => {
  stub.project = async () => PROJECT;
  stub.health = async () => ({});
  stub.projectHealth = async () => ({ lights: [
    { axis: "进度", light: "ok", score: 90, why: "按计划", link: "plan" },
    { axis: "知识", light: "y", score: 60, why: "2 章不能写", link: "kb" }], issues: [] });
  const c = await render(<Overview code="BANK-A" />);
  const hl = c.querySelector('section[aria-label="项目健康"]');
  expect([...hl.querySelectorAll("li a")].map((a) => a.getAttribute("href"))).toEqual(["/project/BANK-A/plan", "/kb/health"]);
});

test("AC-home-12 自检断言 6：标准深度会议轴没有“月度例会”，深度交付才有", async () => {
  stub.project = async () => PROJECT;
  stub.health = async () => ({});
  let c = await render(<Overview code="BANK-A" />);
  const names = () => [...c.querySelectorAll('section[aria-label="进度"] .tl6 > a b')].map((b) => b.textContent);
  expect(names()).not.toContain("月度例会");
  act(() => root.unmount()); el.remove();
  stub.project = async () => ({ ...PROJECT, depth: "deep" });
  c = await render(<Overview code="BANK-A" />);
  expect(names()).toContain("月度例会");
});

// issue 1801（负责人 12-20 选 A）：驾驶舱关口卡只给入口——看条件弹框只读，放行跳节点页、登记变更跳交付管理 › 变更
const GATE0 = { released: null, allowed_actions: ["release"], checks: [
  { key: "gaps", label: "缺口都有去向", met: true, detail: "3 / 3" },
  { key: "ready", label: "知识准备度无红格", met: false, detail: "1 个红格", to: "p0-facts?view=kb", to_label: "去看知识准备度" }] };
const GATES = (pm) => ({ gates: [{ id: "1", name: "关口 ①", title: "确认单与授权书签回", meeting: "n1-meet", released: null,
  checks: [{ key: "ack", label: "确认单签回", met: true, detail: "已签回" }] }], allowed_actions: pm ? ["edit_map"] : [] });
const gateStub = (g0, pm) => {
  stub.project = async () => PROJECT;
  stub.health = async () => ({});
  stub.gate0 = async () => g0;
  stub.gates = async () => GATES(pm);
};

test("AC-home-09 动作“看条件”：当前关口有 1 项条件未满足——弹框逐项列条件，缺项带链接，弹框里不给放行按钮", async () => {
  gateStub(GATE0, false);
  const c = await render(<Overview code="BANK-A" />);
  const card = c.querySelector('section[aria-label="关口卡"]');
  expect(card.textContent).toContain("关口 0");
  expect(card.textContent).toContain("未满足 1 项");
  const look = [...card.querySelectorAll("button")].find((b) => b.textContent === "看条件");
  await act(async () => { look.click(); });
  const box = document.querySelector('section[aria-label="关口 0 · 立项内部放行"]');
  expect([...box.querySelectorAll("[data-check]")].map((x) => x.dataset.met)).toEqual(["1", "0"]);
  expect(box.querySelector('a[href="/project/BANK-A/p0-facts?view=kb"]').textContent).toContain("去看知识准备度");
  expect([...box.querySelectorAll("button")].some((b) => b.textContent === "放行")).toBe(false);
  // 非项目经理：卡上没有放行、登记变更
  expect(card.textContent).not.toContain("登记变更");
  expect([...card.querySelectorAll("button")].some((b) => b.textContent === "放行")).toBe(false);
});

test("AC-home-10 动作“放行”：项目经理——条件未满足时置灰并列缺项；全满足时跳对应节点页放行（带回跳）", async () => {
  gateStub(GATE0, true);
  let c = await render(<Overview code="BANK-A" />);
  let card = c.querySelector('section[aria-label="关口卡"]');
  const btn = [...card.querySelectorAll("button")].find((b) => b.textContent === "放行");
  expect(btn.disabled).toBe(true);
  expect(card.querySelector('[aria-label="放行缺项"]').textContent).toContain("知识准备度无红格");
  act(() => root.unmount()); el.remove();
  gateStub({ ...GATE0, checks: GATE0.checks.map((x) => ({ ...x, met: true })), released: { by: "经理甲", at: "2026-12-01T02:00:00Z" } }, true);   // 关口 0 已放行且条件仍满足 → 当前是关口 ①，全满足（issue 2329：放行后被推翻会先显示关口 0 需更新）
  c = await render(<Overview code="BANK-A" />);
  card = c.querySelector('section[aria-label="关口卡"]');
  expect(card.textContent).toContain("关口 ①");
  expect(card.querySelector('a[href="/project/BANK-A/n1-meet"]').textContent).toContain("放行");
});

test("AC-home-11 动作“登记变更”：项目经理——跳交付管理 › 变更（带回跳），变更弹框与需更新、补签在变更页办", async () => {
  gateStub(GATE0, true);
  const c = await render(<Overview code="BANK-A" />);
  const a = c.querySelector('section[aria-label="关口卡"] a[href="/project/BANK-A/change"]');
  expect(a.textContent).toContain("登记变更");
});

// issue 1803：附录 F.2 首次进入“看示例（BANK-A）”，AC-home-02 后半句
test("AC-home-02 后半句：新项目首次进入有“看示例（BANK-A）”，示例只读带水印、不调接口，关闭后页面计数不变", async () => {
  const calls = [];
  stub.project = async () => PROJECT;
  stub.health = async () => ({});
  stub.panorama = async () => ({ nodes: [], edges: [], current: 0 });
  stub.members = async () => [{ username: "u1", display_name: "经理甲", project_role: "manager" }];
  stub.gapJudgement = async () => ({ items: [], cards: [] });
  stub.keyPersons = async () => ({ persons: [] });
  for (const k of Object.keys(stub)) { const f = stub[k]; stub[k] = (...a) => { calls.push(k); return f(...a); }; }
  const c = await render(<Overview code="BANK-A" />);
  const page = () => [...c.querySelectorAll("section")].map((s) => s.textContent).join("|") + c.querySelector('[aria-label="本项目待办"]').textContent;
  const before = [page(), calls.length];
  const b = [...c.querySelectorAll("button")].find((x) => x.textContent === "看示例（BANK-A）");
  await act(async () => { b.click(); });
  const box = c.querySelector('[aria-label="只读示例"]');
  expect(box.querySelector(".sample-mark").textContent).toBe("示例");
  expect(c.querySelector("dialog").getAttribute("aria-label")).toContain("BANK-A");
  expect(box.textContent).toContain("关键发现");
  expect(box.querySelector("a, button")).toBeNull();   // 只读：示例里没有链接和按钮
  await act(async () => { c.querySelector('button[aria-label="关闭"]').click(); });
  expect(c.querySelector('[aria-label="只读示例"]')).toBeNull();
  expect([page(), calls.length]).toEqual(before);
});

test("有交付件的项目不再出“看示例”", async () => {
  stub.project = async () => ({ ...PROJECT, deliverables: [{ code: "D1", title: "调研计划", status: "draft" }] });
  stub.health = async () => ({});
  const c = await render(<Overview code="BANK-A" />);
  expect(c.textContent).not.toContain("看示例（BANK-A）");
});

// issue 2002（60-v10 驾驶舱）：顶部三栏、知识 / 客户资料 / 本项目待办一行、动态时间线与打印预览按钮
test("issue 2002 三栏：录入为顾问、审阅为项目经理、签字或客户确认为客户授权书签字人；离任的不算", async () => {
  const { trioOf } = await import("./Overview.jsx");
  const t = trioOf([{ username: "u1", display_name: "经理甲", project_role: "manager" }, { username: "u2", display_name: "顾问乙", project_role: "member" }],
    [{ name: "联系人甲", signer: true }, { name: "联系人丙", signer: false }]);
  expect(t.map(([c, n]) => `${c}:${n.join("、")}`)).toEqual(["录入:顾问乙", "审阅:经理甲", "签字或客户确认:联系人甲"]);
  stub.project = async () => PROJECT;
  stub.members = async () => [{ username: "u1", display_name: "经理甲", project_role: "manager" }];
  stub.keyPersons = async () => ({ persons: [{ id: 1, name: "联系人乙", signer: true, status: "left" }] });
  stub.kbLine = async () => ({ defined: true, client_missing: 9, knowledge_blocked: 1, writable: 3, total: 4 });
  const c = await render(<Overview code="BANK-A" />);
  const trio = c.querySelector('[aria-label="录入审阅签字"]');
  expect([...trio.children].map((d) => d.querySelector("b").textContent)).toEqual(["未登记", "经理甲", "未登记"]);
  const one = c.querySelector('.oneline[aria-label="知识与客户资料"]');
  expect(one.textContent).toContain("客户资料：9 项未到");
  expect(one.querySelector('a[href="/project/BANK-A/n2-run?tab=collect"]')).toBeTruthy();
  expect(one.querySelector('a[aria-label="本项目待办"]').getAttribute("href")).toBe("/my-tasks?project=BANK-A");
});

test("issue 2002 动态时间线按钮打开抽屉并取项目动态；打印预览走浅色打印", async () => {
  stub.project = async () => PROJECT;
  const tl = vi.fn(async () => ({ items: [], next_before: null }));
  stub.timeline = tl;
  const print = vi.fn();
  vi.stubGlobal("print", print);
  const c = await render(<Overview code="BANK-A" />);
  const b = (t) => [...c.querySelectorAll("button")].find((x) => x.textContent === t);
  await act(async () => { b("动态时间线").click(); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(tl).toHaveBeenCalledWith("BANK-A", { deliverable: "", before: null });
  expect(document.body.textContent).toContain("还没有动态");
  await act(async () => { b("打印预览").click(); });
  expect(print).toHaveBeenCalled();
});
