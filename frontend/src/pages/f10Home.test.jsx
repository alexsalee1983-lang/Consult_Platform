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
