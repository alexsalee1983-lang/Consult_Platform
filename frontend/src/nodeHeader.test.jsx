// issue 1498（59 稿自检断言转前端测试）：NodeHeader 5 态状态行与左栏状态灯。
// 5 态灯色与形各不相同且只用令牌；状态文案按角色；左栏每段数字与我的任务一致；“需更新”点开有变更说明入口。只用虚拟客户。
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { mineBySeg, nodeState, segOfLink, STATE_LAMP, STATES, who } from "./cockpit/nodeState.js";
import { projectTally } from "./tasks/view.js";

const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("./auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }) }));
const { default: NodeHeader } = await import("./components/NodeHeader.jsx");
const { default: ProjectRail } = await import("./components/ProjectRail.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/project/BANK-A/n3-report") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><Routes><Route path="*" element={node} /></Routes></MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; for (const k in stub) delete stub[k]; });

const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "theme.css"), "utf8");
const rule = (sel) => {
  const m = css.match(new RegExp(`(^|\\n)\\${sel} \\{([^}]*)\\}`));
  return m ? m[2].trim() : "";
};

test("5 态灯：色与形各不相同，颜色只用令牌", () => {
  const rules = STATES.map((s) => rule(`.l-${STATE_LAMP[s]}`));
  expect(rules.every(Boolean)).toBe(true);
  expect(new Set(rules).size).toBe(5);
  for (const r of [...rules, rule(".l-st")]) {
    expect(r).not.toMatch(/#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(/i);
    expect(r).toMatch(/var\(--/);
  }
  // 待客户与 Agent 起草中同为青色，必须靠形状分：一个空心带时钟，一个半实心
  expect(rule(".l-c")).not.toEqual(rule(".l-b"));
  expect(rule(".l-st")).toContain("var(--amber)");   // 需更新 = 琥珀小点（总成附录 B 第 1 条）
});

test("状态文案按角色翻译：轮到人时本人有卡或本人是该环节的项目经理 → 待你处理，否则说清是谁", () => {
  const r = { state: "review", owner: "项目经理", mine: 0 };
  expect(who(r, { isPm: true })).toBe("待你处理");
  expect(who(r, { isPm: false })).toBe("待项目经理处理");
  expect(who({ ...r, owner: "顾问", mine: 2 }, { isPm: false })).toBe("待你处理");
  expect(who({ state: "blocked" })).toBe("等前置");
  expect(who({ state: "drafting" })).toBe("Agent 起草中");
  expect(who({ state: "client" })).toBe("待客户");
  expect(who({ state: "done" })).toBe("已定稿");
  expect(nodeState([{ state: "done" }, { state: "client" }, { state: "blocked" }])).toBe("client");
  expect(nodeState([{ state: "done" }, { state: "done" }])).toBe("done");
});

test("任务链接落段与后端一致；各段数字合计不超过本项目待办数", () => {
  expect(segOfLink("/project/BANK-A/docs?d=D4", "BANK-A")).toBe("n3-report");
  expect(segOfLink("/project/BANK-A/deliverables/D5", "BANK-A")).toBe("n4-plan");
  expect(segOfLink("/project/BANK-A/n2-run?tab=daily&day=3", "BANK-A")).toBe("n2-run");
  expect(segOfLink("/project/GRID-B/n2-run", "BANK-A")).toBe("");
  const tasks = [
    { project_code: "BANK-A", link: "/project/BANK-A/docs?d=D4" }, { project_code: "BANK-A", link: "/project/BANK-A/n3-meet?tab=back" },
    { project_code: "BANK-A", link: "/project/BANK-A/plan" }, { project_code: "BANK-A", link: "/project/BANK-A/docs?d=D1", blocked: "别人" },
    { project_code: "GRID-B", link: "/project/GRID-B/docs?d=D4" },
  ];
  const m = mineBySeg(tasks, "BANK-A");
  expect(m).toEqual({ "n3-report": 1, "n3-meet": 1, plan: 1 });
  expect(Object.values(m).reduce((a, b) => a + b, 0)).toBe(projectTally(tasks, "BANK-A").n);
});

const step = (o) => ({ seg: "n3-report", label: "报告", state: "review", stale: [], due: "2027-01-12", missing: [], mine: 0, client: 0, owner: "顾问", ...o });

test("NodeHeader：等前置列还缺什么（可点去补），截止日、只看待我处理开关在页头", async () => {
  const c = await render(<NodeHeader code="BANK-A" step={step({ state: "blocked", missing: [{ label: "现场访谈 · 回收", to: "n2-back" }] })} />);
  const h = c.querySelector('[aria-label="该谁动手"]');
  expect(h.dataset.state).toBe("blocked");
  expect(h.querySelector(".l.l-g")).not.toBeNull();
  expect(h.textContent).toContain("等前置");
  expect(h.querySelector('[aria-label="还缺什么"] a').getAttribute("href")).toBe("/project/BANK-A/n2-back");
  expect(h.textContent).toContain("截止 01-12");
  const b = [...h.querySelectorAll("button")].find((x) => x.textContent === "只看待我处理");
  expect(b.getAttribute("aria-pressed")).toBe("false");
  await act(async () => { b.click(); });
  expect(b.getAttribute("aria-pressed")).toBe("true");
});

test("NodeHeader：需更新琥珀小点，点开展开变更说明入口", async () => {
  const c = await render(<NodeHeader code="BANK-A" step={step({ stale: [{ what: "上游《事实清单》在本稿之后有改动", why: "上游已变", to: "n3-facts?d=D3" }] })} isPm />);
  expect(c.querySelector('[aria-label="变更说明"]')).toBeNull();
  const b = c.querySelector("button.stale");
  expect(b.textContent).toBe("需更新 1");
  expect(b.querySelector(".l-st")).not.toBeNull();
  await act(async () => { b.click(); });
  const ul = c.querySelector('[aria-label="变更说明"]');
  expect(ul.textContent).toContain("上游已变");
  expect(ul.querySelector("a").getAttribute("href")).toBe("/project/BANK-A/n3-facts?d=D3");
});

const NS = { depth: "standard", mine_total: 2, nodes: [
  { id: "n0", name: "立项", steps: [{ seg: "p0-contract", state: "done", stale: [] }, { seg: "p0-team", state: "done", stale: [] }, { seg: "p0-kb", state: "done", stale: [] }] },
  { id: "n1", name: "启动会", steps: [{ seg: "n1-mat", state: "done", stale: [] }, { seg: "n1-meet", state: "client", stale: [] }] },
  { id: "n2", name: "现场访谈", steps: [{ seg: "n2-prep", state: "review", stale: [{ what: "x", why: "y", to: "n1-mat?d=D1" }] }, { seg: "n2-run", state: "drafting", stale: [] }, { seg: "n2-back", state: "blocked", stale: [] }] },
  { id: "n3", name: "中期汇报", steps: [{ seg: "n3-facts", state: "blocked", stale: [] }, { seg: "n3-report", state: "blocked", stale: [] }, { seg: "n3-slides", state: "blocked", stale: [] }, { seg: "n3-meet", state: "blocked", stale: [] }] },
] };

test("左栏：5 态灯 + 需更新小点；段名右侧数字与我的任务一致；点段名只展开收拢、不记忆", async () => {
  stub.project = async () => ({ code: "BANK-A", depth: "standard", phase: 1, deliverables: [] });
  stub.panorama = async () => ({ columns: [], nodes: [] });
  stub.nodeStates = async () => NS;
  stub.myTasks = async () => ({ tasks: [
    { project_code: "BANK-A", kind: "confirmation", ref_id: 1, link: "/project/BANK-A/docs?d=D2" },
    { project_code: "BANK-A", kind: "selfeval", ref_id: 2, link: "/project/BANK-A/n2-prep?tab=survey" },
    { project_code: "GRID-B", kind: "selfeval", ref_id: 3, link: "/project/GRID-B/n2-prep?tab=survey" }] });
  const set = vi.spyOn(globalThis.localStorage, "setItem");
  const c = await render(<ProjectRail code="BANK-A" />, "/project/BANK-A/n2-prep");
  const kid = (s) => c.querySelector(`a[href="/project/BANK-A/${s}"]`);
  expect(kid("n2-prep").dataset.light).toBe("review");
  expect(kid("n2-prep").querySelector(".l.l-y")).not.toBeNull();
  expect(kid("n2-prep").querySelector(".l-st")).not.toBeNull();   // 需更新小点
  expect(kid("n2-prep").querySelector(".n").textContent).toBe("2");
  const nd = c.querySelector('[data-node="n2"] button');
  expect(nd.querySelector(".n").textContent).toBe("2");
  expect(c.querySelector('a[href="/project/BANK-A"]').textContent).toBe("驾驶舱2");   // 与驾驶舱同源
  const n1 = c.querySelector('[data-node="n1"] button');
  expect(n1.querySelector(".l.l-c")).not.toBeNull();             // 启动会节点：待客户
  await act(async () => { n1.click(); });
  expect(n1.getAttribute("aria-expanded")).toBe("true");
  await act(async () => { n1.click(); });
  expect(n1.getAttribute("aria-expanded")).toBe("false");
  expect(set.mock.calls.filter(([k]) => /rail|node|tree/i.test(k))).toEqual([]);
  set.mockRestore();
});
