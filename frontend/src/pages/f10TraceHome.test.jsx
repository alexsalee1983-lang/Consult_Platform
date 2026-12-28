// 六期 #2323：总成附录 F.10 驾驶舱（`#home`）验收用例追溯——补 f10Home.test.jsx / pages.test.jsx 未逐条断言的 Then。只用虚拟客户 BANK-A。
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
const { default: ProjectRail } = await import("../components/ProjectRail.jsx");
const { DocsTable } = await import("../components/DocsBoard.jsx");
const { projectTally } = await import("../tasks/view.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const DELIVS = [{ code: "D1", title: "调研计划", status: "draft" }, { code: "D2", title: "访谈提纲", status: "signed" }];
const PROJECT = {
  code: "BANK-A", service: "安全运营中心建设", industry: "银行", tier: "standard", depth: "standard", phase: 1, phase_name: "调研",
  week: 3, total_weeks: 12, retention_state: "active", deliverables: DELIVS, confirmations: [],
};
const PANO = { nodes: [], edges: [], current: 0 };
const TASKS = [{ project_code: "BANK-A", kind: "confirmation", ref_id: 7, title: "组织与人员矛盾", overdue: true },
  { project_code: "BANK-A", kind: "selfeval", ref_id: 8, title: "自评" }, { project_code: "GRID-B", kind: "confirmation", ref_id: 9, title: "他项目" }];
function stubAll() {
  stub.project = async () => PROJECT;
  stub.health = async () => ({});
  stub.panorama = async () => PANO;
  stub.members = async () => [{ username: "u1", display_name: "经理甲", project_role: "manager" }];
  stub.gapJudgement = async () => ({ items: [], cards: [] });
  stub.keyPersons = async () => ({ persons: [] });
  stub.myTasks = async () => ({ tasks: TASKS });
}

test("AC-home-01 打开驾驶舱：页头“驾驶舱”；一行“本项目待办 1 · 逾期 1 →”；不列待办；①～⑧依次出现", async () => {
  stubAll();
  stub.myTasks = async () => ({ tasks: [TASKS[0], TASKS[2]] });
  const c = await render(<Overview code="BANK-A" />);
  expect(c.querySelector("h1").textContent).toBe("驾驶舱");
  expect(c.querySelector('a[aria-label="本项目待办"]').textContent.replace(/\s+/g, "")).toContain("本项目待办1·逾期1");
  expect(c.querySelector('section[aria-label="现在要你做"]')).toBeNull();
  const marks = [...c.textContent.matchAll(/[①②③④⑤⑥⑦⑧]/g)].map((m) => m[0]);
  const first = [...new Set(marks)];
  expect(first.join("")).toBe("①②③④⑤⑥⑦");   // 按先后顺序首次出现；⑧ 交付管理摘要块标题不带圈号，在 ⑦ 之后
  const secs = [...c.querySelectorAll("section")].map((s) => s.getAttribute("aria-label"));
  expect(secs.indexOf("交付管理摘要")).toBeGreaterThan(secs.indexOf("交付件状态"));
});

test("AC-home-04 全景接口出错：“工序与关口”区块给重试，其余区块照常", async () => {
  stubAll();
  let n = 0;
  stub.panorama = async () => { if (n++ === 0) throw new Error("x"); return PANO; };
  const c = await render(<Overview code="BANK-A" />);
  const fail = [...c.querySelectorAll('[role="alert"]')].find((x) => x.textContent.includes("工序与关口"));
  expect(fail.textContent).toContain("这部分没取到");
  expect(c.querySelector('section[aria-label="档位对照"]')).toBeTruthy();   // 其余区块照常
  expect(c.querySelector('section[aria-label="关键发现"]')).toBeTruthy();
  expect(c.querySelector('section[aria-label="交付件状态"]').textContent).toContain("调研计划");
  await act(async () => { [...fail.querySelectorAll("button")].find((b) => b.textContent === "重试").click(); });
  await tick();
  expect([...c.querySelectorAll('[role="alert"]')].some((x) => x.textContent.includes("工序与关口"))).toBe(false);
});

test("AC-home-06 点“本项目待办”：到“我的任务”并只看本项目（?project=BANK-A），数字与我的任务口径一致", async () => {
  stubAll();
  const c = await render(<Overview code="BANK-A" />);
  const a = c.querySelector('a[aria-label="本项目待办"]');
  expect(a.getAttribute("href")).toBe("/my-tasks?project=BANK-A");
  expect(a.textContent.replace(/\s+/g, "")).toContain("本项目待办2·逾期1");
});

test("AC-home-13 同一数字同源：待办数、交付件名称与数量在驾驶舱、左栏角标、我的任务口径、交付件总表一致", async () => {
  stubAll();
  stub.customizations = async () => ({ items: [], needs_update: {} });
  stub.clientAcks = async () => ({ applies: false });
  stub.clientFiles = async () => ({ kinds: [], exports: [] });
  stub.researchWeekly = async () => ({ on: false });
  const c = await render(<Overview code="BANK-A" />);
  const n = projectTally(TASKS, "BANK-A");   // 我的任务口径（本项目件数、逾期数）
  expect(n).toEqual({ n: 2, overdue: 1 });
  expect(c.querySelector('a[aria-label="本项目待办"]').textContent.replace(/\s+/g, "")).toContain(`本项目待办${n.n}·逾期${n.overdue}`);
  const dash = c.querySelector('section[aria-label="交付件状态"]');
  const dashNames = [...dash.querySelectorAll("a.ck-dl")].map((x) => x.textContent.trim());
  act(() => root.unmount()); el.remove();
  const c2 = await render(<ProjectRail code="BANK-A" />);
  expect(c2.querySelector('a[href="/project/BANK-A"]').textContent).toBe(`驾驶舱${n.n}`);
  act(() => root.unmount()); el.remove();
  const c3 = await render(<DocsTable p={{ code: "BANK-A", deliverables: DELIVS }} out={null} onChanged={() => {}} />);
  const tblNames = [...c3.querySelectorAll('table[aria-label="交付件总表"] tbody tr td:first-child a')].map((x) => x.textContent.trim());
  expect(dashNames).toHaveLength(DELIVS.length);
  expect(tblNames).toEqual(dashNames);
});

test("AC-home-14 资质边界：档位对照条与④关键发现写“只做差距分析、符合性初判和整改建议”“不是测评或认证结论”", async () => {
  stubAll();
  const c = await render(<Overview code="BANK-A" />);
  expect(c.querySelector('section[aria-label="档位对照"]').textContent).toContain("只做差距分析、符合性初判和整改建议");
  expect(c.querySelector('section[aria-label="关键发现"]').textContent).toContain("不是测评或认证结论");
});
