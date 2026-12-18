// 六期 A247（总成 2.10；演示 v10 自检断言 4b“本页待你处理卡片数 = 待办源”）：PageTodo 公共组件。
// 只取我的任务、按 项目 + 页面 过滤；数目与左栏角标同源；签、审排前；截止日逾期红字；办完消失；无事时显示下一步。只用虚拟客户。
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { mineBySeg } from "./cockpit/nodeState.js";
import { notifyTodos } from "./cockpit/view.js";
import { projectTally } from "./tasks/view.js";

const stub = {};
vi.mock("./api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
const { default: PageTodo, pageTodos, nextStep } = await import("./components/PageTodo.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/project/BANK-A/n3-report") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><Routes><Route path="*" element={node} /></Routes></MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); for (const k of Object.keys(stub)) delete stub[k]; });

const T = (kind, ref_id, link, extra = {}) => ({ kind, ref_id, title: `事项 ${ref_id}`, link, project_code: "BANK-A", group: "material", action: "去处理", due: "", overdue: false, ...extra });
const TASKS = [
  T("selfeval", 1, "/project/BANK-A/n3-report?tab=a", { group: "material", due: "2026-12-20" }),
  T("deliverable_review", 2, "/project/BANK-A/n3-report", { group: "sign", title: "签发 现状评估报告", action: "去签", due: "2026-12-10", overdue: true }),
  T("approval", 3, "/project/BANK-A/n3-report", { group: "approve" }),
  T("selfeval", 4, "/project/BANK-A/n3-report", { blocked: "等前置" }),                    // 被阻塞的不进
  T("selfeval", 5, "/project/GRID-B/n3-report", { project_code: "GRID-B" }),              // 别的项目不进
  T("selfeval", 6, "/project/BANK-A/n2-prep"),                                             // 别的页不进
];

test("本页待你处理数 = 左栏本段角标；驾驶舱 = 本项目待办数", () => {
  const bySeg = mineBySeg(TASKS, "BANK-A");
  for (const seg of ["n3-report", "n2-prep", "n4-plan"]) expect(pageTodos(TASKS, "BANK-A", seg).length).toBe(bySeg[seg] || 0);
  expect(pageTodos(TASKS, "BANK-A").length).toBe(projectTally(TASKS, "BANK-A").n);
});

test("卡片：签、审排前；做什么 + 截止（逾期红字）+ 一个主按钮直达任务", async () => {
  stub.myTasks = () => Promise.resolve({ tasks: TASKS });
  const c = await render(<PageTodo code="BANK-A" seg="n3-report" />);
  const box = c.querySelector(".ptodo");
  expect(box.querySelector(".pth").textContent).toBe("待你处理（3）");
  const cards = [...box.querySelectorAll(".ptc")];
  expect(cards.map((x) => x.querySelector(".u-chip").textContent)).toEqual(["签", "审", "补资料"]);
  expect(cards[0].querySelector(".ptt").textContent).toBe("签发 现状评估报告");
  expect(cards[0].querySelector(".pdue").className).toContain("late");
  expect(cards[0].querySelector(".pdue").textContent).toContain("12-10");
  expect(cards[2].querySelector(".pdue").className).not.toContain("late");
  for (const x of cards) expect(x.querySelectorAll("a.u-btn.pri, button.u-btn.pri").length).toBe(1);
  expect(cards[0].querySelector("a.u-btn").getAttribute("href")).toBe("/project/BANK-A/n3-report");
  expect(cards[0].querySelector("a.u-btn").textContent).toBe("去签");
});

test("办完即消失：任务状态变化后重新取数，卡片随之减少（不靠前端隐藏）", async () => {
  let xs = TASKS;
  stub.myTasks = () => Promise.resolve({ tasks: xs });
  const c = await render(<PageTodo code="BANK-A" seg="n3-report" />);
  expect(c.querySelectorAll(".ptc").length).toBe(3);
  xs = TASKS.filter((t) => t.ref_id !== 2);
  await act(async () => { notifyTodos(); await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelectorAll(".ptc").length).toBe(2);
  expect(c.querySelector(".pth").textContent).toBe("待你处理（2）");
});

test("无事可做：一行“下一步：MM-DD 事项”，取计划里最近一件未完成的里程碑", async () => {
  const plan = { today: "2026-12-17", milestones: [
    { what: "启动会", planned: "2026-12-10", status: "done" },
    { what: "方案评审会", planned: "2027-01-20", status: "pending" },
    { what: "中期汇报会", planned: "2027-01-10", predicted: "2027-01-14", status: "pending" },
  ] };
  expect(nextStep(plan)).toBe("01-14 中期汇报会");
  expect(nextStep(null)).toBe("");
  stub.myTasks = () => Promise.resolve({ tasks: TASKS });
  stub.pm = () => Promise.resolve({ plan });
  const c = await render(<PageTodo code="BANK-A" seg="n4-plan" />);
  const box = c.querySelector(".ptodo.empty");
  expect(box.textContent).toBe("无事可做 · 下一步：01-14 中期汇报会");
  expect(c.querySelector(".ptc")).toBeNull();
});

test("取数失败不吞：显示“没取到，重试”", async () => {
  stub.myTasks = () => Promise.reject(new Error("x"));
  const c = await render(<PageTodo code="BANK-A" seg="n3-report" />);
  expect(c.textContent).toContain("待你处理");
  expect(c.querySelector("button")).not.toBeNull();
});

test("样式只用令牌：琥珀左边框卡片、逾期红字", () => {
  const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "theme.css"), "utf8");
  expect(css).toMatch(/\.ptc \{[^}]*border-left: 3px solid var\(--amber\)/);
  expect(css).toMatch(/\.pdue\.late \{ color: var\(--crim\); \}/);
});
