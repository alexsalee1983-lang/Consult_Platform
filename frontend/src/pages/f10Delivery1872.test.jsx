// 六期 issue 1872：总成附录 F.10 续第五批——交付管理（AC-docs-NN）与交付设置 / 团队（AC-settings-NN）验收用例转前端测试。
// 只补 delivery.test.jsx、delivery1373.test.jsx 与各组件测试没覆盖的；已覆盖的已在原测试名前加 AC 编号，对照表见 PR 描述。只用虚拟客户 BANK-A。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};   // 未填的接口一直挂起
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: { username: "u1", roles: ["consultant"] } }) }));
const { DeliveryManagePage, DeliverySettingsPage } = await import("./Delivery.jsx");
const { default: Overview } = await import("./Overview.jsx");
const { LOADING_TEXT } = await import("../components/common.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
const mounted = [];
const tick = (ms = 0) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
async function render(node, path = "/") {
  const el = document.body.appendChild(document.createElement("div"));
  const root = createRoot(el);
  mounted.push([root, el]);
  await act(async () => { root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await tick();
  return el;
}
afterEach(() => {
  for (const [root, el] of mounted.splice(0)) { act(() => root.unmount()); el.remove(); }
  for (const k in stub) delete stub[k];
});

const PROJECT = { code: "BANK-A", service: "安全运营中心建设", industry: "银行", tier: "standard", depth: "standard", phase: 1, phase_name: "调研",
  week: 3, total_weeks: 12, retention_state: "active", confirmations: [],
  deliverables: [{ code: "D1", title: "现状差距分析", status: "signed" }, { code: "D2", title: "调研包", status: "review" }, { code: "D3", title: "差距分析报告", status: "drafting" }] };
const fail = (status) => async () => { throw Object.assign(new Error("服务暂不可用"), { status }); };
const click = (el) => act(async () => { el.click(); });
const byText = (c, sel, t) => [...c.querySelectorAll(sel)].find((b) => b.textContent.includes(t));
function setValue(el, v) {
  const proto = el.tagName === "SELECT" ? HTMLSelectElement.prototype : el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v);
  el.dispatchEvent(new Event(el.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
}

const MANAGE = (path) => render(<Routes>{["docs", "plan", "change", "exc"].map((s) => (
  <Route key={s} path={`/project/:code/${s}`} element={<DeliveryManagePage code="BANK-A" />} />))}</Routes>, path);
const SETTINGS = (path = "/project/BANK-A/settings?tab=team") => render(<Routes>
  <Route path="/project/:code/settings" element={<DeliverySettingsPage code="BANK-A" />} /></Routes>, path);

// —— 交付管理 ——

test("AC-docs-02 加载：项目数据还没返回时页签照出，内容区只出加载提示，不渲染交付件总表", async () => {
  const c = await MANAGE("/project/BANK-A/docs");
  expect(c.querySelector('nav[aria-label="交付管理页签"]')).toBeTruthy();
  expect(c.textContent).toContain(LOADING_TEXT);
  expect(c.querySelector('table[aria-label="交付件总表"]')).toBeNull();
});

test("AC-docs-03 出错：项目接口出错给出错提示与重试，重试成功出交付件总表", async () => {
  stub.project = fail(500);
  const c = await MANAGE("/project/BANK-A/docs");
  expect(c.textContent).toContain("加载失败");
  expect(c.querySelector('[aria-label="项目不存在"]')).toBeNull();
  stub.project = async () => PROJECT;
  stub.outputs = async () => ({ stages: [], closeout: [] });
  stub.gateSigns = async () => ({ gates: [] });
  await click(byText(c, "button", "重试"));
  await tick();
  expect(c.querySelector('table[aria-label="交付件总表"]')).toBeTruthy();
  expect(c.textContent).not.toContain("加载失败");
});

test("AC-docs-04 空态：变更登记册没有条目写“还是空的”和下一步“记为变更”，不出现 undefined / NaN / null", async () => {
  stub.project = async () => PROJECT;
  stub.changeOrders = async () => ({ items: [], summary: { baseline: 1, conclusion: "还没有已生效的变更" } });
  const c = await MANAGE("/project/BANK-A/change");
  const reg = c.querySelector('section[aria-label="变更登记册"]');
  expect(reg.textContent).toContain("变更登记册还是空的");
  expect(reg.textContent).toContain("记为变更");
  expect(reg.querySelector('table[aria-label="变更登记表"]')).toBeNull();
  expect(c.textContent).not.toMatch(/undefined|NaN|null/);
});

test("AC-docs-05 无权限：非项目成员（接口 404）四页签都只出“项目不存在或你不是成员”，不出项目名", async () => {
  stub.project = fail(404);
  for (const s of ["docs", "plan", "change", "exc"]) {
    const c = await MANAGE(`/project/BANK-A/${s}`);
    const box = c.querySelector('[aria-label="项目不存在"]');
    expect(box.textContent).toContain("项目不存在或你不是成员");
    expect(box.querySelector('a[href="/projects"]')).toBeTruthy();
    expect(c.textContent).not.toContain("安全运营中心建设");
    expect(c.querySelector("section")).toBeNull();
  }
});

test("AC-docs-06 动作“打开”：交付件总表每行名链到该交付件页", async () => {
  stub.project = async () => PROJECT;
  stub.outputs = async () => ({ stages: [], closeout: [] });
  const c = await MANAGE("/project/BANK-A/docs");
  const links = [...c.querySelectorAll('table[aria-label="交付件总表"] tbody tr td:first-child a')];
  expect(links.length).toBe(3);
  for (const a of links) expect(a.getAttribute("href")).toMatch(/^\/project\/BANK-A\//);
  expect(new Set(links.map((a) => a.getAttribute("href"))).size).toBe(3);
});

// AC-docs-07 补签：交付件总表尚无“补签”动作，待 issue 1880 实现后补成正式测试。
test.todo("AC-docs-07 动作“补签”：签署人见“补签”并打开签署弹框；非签署人、未签或无“需更新”的行不出按钮（issue 1880）");

test("AC-docs-16 一致性：交付件总表与驾驶舱 ⑦ 交付件状态名称、数量、去向一致（同读项目交付件，2.12 ③）", async () => {
  stub.project = async () => PROJECT;
  stub.health = async () => ({});
  stub.outputs = async () => ({ stages: [], closeout: [] });
  const home = await render(<Overview code="BANK-A" />);
  const fromHome = [...home.querySelectorAll('section[aria-label="交付件状态"] a.ck-dl')].map((a) => [a.textContent.trim(), a.getAttribute("href")]);
  const docs = await MANAGE("/project/BANK-A/docs");
  const fromDocs = [...docs.querySelectorAll('table[aria-label="交付件总表"] tbody tr td:first-child a')].map((a) => [a.textContent.trim(), a.getAttribute("href")]);
  expect(fromHome.length).toBe(3);
  expect(fromDocs).toEqual(fromHome);
});

// —— 交付设置与团队 ——

const MEMBERS = [{ username: "u1", display_name: "经理甲", project_role: "manager" }, { username: "u2", display_name: "顾问乙", project_role: "member" }];

test("AC-settings-02 加载：项目数据还没返回时页签照出，只出加载提示，不渲染成员与定制", async () => {
  const c = await SETTINGS();
  expect(c.querySelector('nav[aria-label="交付设置页签"]')).toBeTruthy();
  expect(c.textContent).toContain(LOADING_TEXT);
  expect(c.querySelector('section[aria-label="项目成员"]')).toBeNull();
});

test("AC-settings-03 出错：转交取数失败只在转交区块给重试，成员面板照常；重试成功出转交", async () => {
  stub.project = async () => PROJECT;
  stub.members = async () => MEMBERS;
  stub.handovers = fail(500);
  const c = await SETTINGS();
  const alert = byText(c, '[role="alert"]', "转交");
  expect(alert.textContent).toContain("这部分没取到");
  expect(c.querySelector('section[aria-label="项目成员"]').textContent).toContain("顾问乙");
  stub.handovers = async () => ({ items: [] });
  await click(alert.querySelector("button"));
  await tick();
  expect(c.querySelector('section[aria-label="转交"]')).toBeTruthy();
  expect(byText(c, '[role="alert"]', "转交")).toBeUndefined();
});

test("AC-settings-04 空态：定制全部沿用产品默认时计数 0、写“本项目全部沿用产品默认。”，不出现 undefined / NaN / null", async () => {
  stub.project = async () => PROJECT;
  stub.customizations = async () => ({ items: [], thresholds: [] });
  const c = await SETTINGS("/project/BANK-A/settings?tab=custom");
  const s = c.querySelector('section[aria-label="与默认不同的项"]');
  expect(s.querySelector(".u-chip").textContent).toBe("0");
  expect(s.textContent).toContain("本项目全部沿用产品默认。");
  expect(c.textContent).not.toMatch(/undefined|NaN|null/);
});

test("AC-settings-05 无权限：非项目成员（接口 404）三页签都只出“项目不存在或你不是成员”，不出项目名", async () => {
  stub.project = fail(404);
  for (const t of ["team", "custom", "fmt"]) {
    const c = await SETTINGS(`/project/BANK-A/settings?tab=${t}`);
    expect(c.querySelector('[aria-label="项目不存在"]').textContent).toContain("项目不存在或你不是成员");
    expect(c.textContent).not.toContain("安全运营中心建设");
    expect(c.querySelector("section")).toBeNull();
  }
});

test("AC-settings-06 只读：项目成员看到“你是只读”，成员面板与转交没有编辑控件", async () => {
  stub.project = async () => ({ ...PROJECT, allowed_actions: [] });
  stub.members = async () => [{ ...MEMBERS[0], username: "u9" }, { ...MEMBERS[1], username: "u1" }];
  stub.handovers = async () => ({ items: [] });
  const c = await SETTINGS();
  expect(c.textContent).toContain("你是只读");
  const m = c.querySelector('section[aria-label="项目成员"]');
  expect(m.textContent).toContain("成员由本项目的项目经理调整。");
  expect(m.querySelectorAll("select, input, button").length).toBe(0);
  const h = c.querySelector('section[aria-label="转交"]');
  expect(h.querySelector('select[aria-label="交出人"]')).toBeNull();
  expect(byText(h, "button", "生成交接摘要")).toBeUndefined();
});

test("AC-settings-07 动作“增删成员”：项目经理勾选同事按所选身份添加；移出先确认，未确认不发请求", async () => {
  stub.project = async () => PROJECT;
  stub.members = async () => MEMBERS;
  stub.handovers = async () => ({ items: [] });
  stub.lookupUsers = async () => [{ username: "u3", display_name: "顾问丙" }];
  stub.putMember = vi.fn(async () => [...MEMBERS, { username: "u3", display_name: "顾问丙", project_role: "member" }]);
  stub.removeMember = vi.fn(async () => MEMBERS.slice(0, 1));
  const c = await SETTINGS();
  await tick(350);   // 同事列表停顿 300 毫秒后查
  const m = c.querySelector('section[aria-label="项目成员"]');
  await click(m.querySelector('ul[aria-label="可添加的同事"] input[type="checkbox"]'));
  await click(byText(m, "button", "添加选中的 1 人为项目成员"));
  await tick();
  expect(stub.putMember).toHaveBeenCalledWith("BANK-A", "u3", "member");
  expect(m.textContent).toContain("顾问丙");
  await click(m.querySelector('button[aria-label="移出 顾问乙"]'));
  expect(document.querySelector("dialog.confirm-dlg")).toBeTruthy();
  expect(stub.removeMember).not.toHaveBeenCalled();
  await click([...document.querySelectorAll("dialog.confirm-dlg button")].find((b) => b.textContent === "取消"));
  await tick();
  expect(stub.removeMember).not.toHaveBeenCalled();
});

test("AC-settings-09 离开走转交：选交出人、接手人生成交接摘要（可改，列一并转交的件数），确认后写“已转交给…”并列转交记录", async () => {
  stub.project = async () => PROJECT;
  stub.members = async () => MEMBERS;
  let rows = [];
  stub.handovers = async () => ({ items: rows });
  stub.draftHandover = vi.fn(async (_, pick) => ({ id: 7, ...pick, summary: "访谈 3 场的追问未闭合（虚拟）", by_agent: true, counts: { todos: 2, deliverables: 1, interviews: 3 } }));
  stub.confirmHandover = vi.fn(async (_, id) => {
    rows = [{ id, from_user: "u2", to_user: "u1", status: "done", counts: { todos: 2, deliverables: 1 } }];
    return { id, to_user: "u1" };
  });
  const c = await SETTINGS();
  const h = c.querySelector('section[aria-label="转交"]');
  await act(async () => { setValue(h.querySelector('select[aria-label="交出人"]'), "u2"); });
  await act(async () => { setValue(h.querySelector('select[aria-label="接手人"]'), "u1"); });
  await click(byText(h, "button", "生成交接摘要"));
  await tick();
  expect(stub.draftHandover).toHaveBeenCalledWith("BANK-A", { from_user: "u2", to_user: "u1" });
  const g = h.querySelector('[aria-label="交接摘要"]');
  expect(g.textContent).toContain("顾问乙 → 经理甲");
  expect(g.textContent).toContain("Agent 草稿，可改");
  expect(g.textContent).toContain("待办 2 条 · 交付件主写 1 份 · 访谈场次 3");
  await act(async () => { setValue(g.querySelector("textarea"), "改过的交接摘要（虚拟）"); });
  await click(byText(g, "button", "确认转交"));
  await tick();
  expect(stub.confirmHandover).toHaveBeenCalledWith("BANK-A", 7, "改过的交接摘要（虚拟）");
  expect(h.querySelector('[role="status"]').textContent).toBe("已转交给经理甲");
  expect(h.textContent).toContain("顾问乙 → 经理甲 · 已转交");
});

test("AC-settings-10 成员时间线：离开的人标“已离开”不删，作业汇总照留；筛“已离开”只剩离开的人", async () => {
  stub.project = async () => PROJECT;
  stub.team = async () => ({ today: "2026-12-20T02:00:00Z", people: [
    { username: "u1", display_name: "经理甲", project_role: "项目经理", active: true, since: "2026-12-01T02:00:00Z", events: [], counts: { signed: 1 } },
    { username: "u2", display_name: "顾问乙", project_role: "项目成员", active: false, since: "2026-12-02T02:00:00Z",
      events: [{ kind: "handover", at: "2026-12-09T02:00:00Z", to_user: "u1" }, { kind: "leave", at: "2026-12-10T02:00:00Z" }], counts: { interviews: 3, sections: 2 } }] });
  const c = await SETTINGS();
  const s = c.querySelector('section[aria-label="成员时间线"]');
  const row = [...s.querySelectorAll('table[aria-label="每人作业汇总"] tbody tr')].find((r) => r.textContent.includes("顾问乙"));
  expect(row.textContent).toContain("已离开");
  expect(row.textContent).toContain("主问 3 场");
  expect(row.textContent).toContain("起草 2 章");
  await click(byText(s, "button", "已离开"));
  expect([...s.querySelectorAll('table[aria-label="每人作业汇总"] tbody tr')].map((r) => r.cells[0].textContent)).toEqual(["顾问乙"]);
  expect(s.textContent).toContain("离开的人只标离开不删");
});
