// 六期 A173（54-v4 我的任务›专家抽检卡）：抽检卡就地弹框，逐条通过 / 不通过，不通过必填理由
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "ex", roles: ["knowledge_expert"] } }),
}));
const { default: MyTasks } = await import("../pages/MyTasks.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(path = "/my-tasks") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><Routes><Route path="/my-tasks" element={<MyTasks />} /></Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const SPOT = { kind: "sample", ref_id: 11, refs: [11, 12, 13], title: "批次 U01 · 3 条待抽检", link: "/kb/review?tab=sample&batch=U01",
  project_code: "", impact: 1, uncertainty: 0, score: 1, blocked: "", folded: false, returnable: false, fields: [],
  situation: "", supplement: "", action: "去抽检", impact_text: "涉及 3 条知识条目", minutes: 15, layer: "week",
  group: "approve", domain: "knowledge", priority: 4, know_type: "认可", card: [], count: 3, batch: "U01" };
const MINE = (tasks) => ({ tasks, kinds: { sample: { name: "抽检", count: tasks.length } }, quota: 10,
  pending: tasks.length, minutes: 15, auto_done: 0, member_projects: 0, week: null });
const ITEMS = [11, 12, 13, 99].map((id) => ({ id, doc_id: `L2-OPS-SOC-TPL-${id}`, title: `告警分级条目 ${id}`, sample_state: "pending" }));

async function openSpot() {
  const c = await render();
  const btn = c.querySelector('button.tk[title="去抽检"]');
  await act(async () => { btn.click(); });
  await tick();
  return [c, c.querySelector('dialog[aria-label="抽检"]')];
}
const setVal = (node, v) => {
  const proto = node.tagName === "SELECT" ? HTMLSelectElement.prototype : HTMLInputElement.prototype;
  Object.getOwnPropertyDescriptor(proto, "value").set.call(node, v);
  node.dispatchEvent(new Event(node.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
};

test("抽检卡就地弹框：只列本卡的条目，逐条通过 / 不通过，提交后重算收卡", async () => {
  let tasks = [SPOT];
  stub.myTasks = () => Promise.resolve(MINE(tasks));
  const asked = [];
  stub.kbSamples = (p) => { asked.push(p); return Promise.resolve({ items: ITEMS }); };
  const sent = [];
  stub.kbSample = (id, d, c) => { sent.push([id, d, c]); if (sent.length === 3) tasks = []; return Promise.resolve({}); };
  const [c, dlg] = await openSpot();
  expect(asked).toEqual([{ batch: "U01" }]);
  const rows = dlg.querySelectorAll("tbody tr");
  expect(rows.length).toBe(3);
  expect(dlg.textContent).not.toContain("条目 99");
  await act(async () => { setVal(rows[1].querySelector("select"), "fail"); });
  await act(async () => { setVal(rows[1].querySelector("input"), "评分锚定与原件不符"); });
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent === "提交").click(); });
  await tick();
  expect(sent).toEqual([[11, "pass", ""], [12, "fail", "评分锚定与原件不符"], [13, "pass", ""]]);
  expect(c.querySelector('dialog[aria-label="抽检"]')).toBeNull();
  expect(c.textContent).not.toContain("3 条待抽检");
});

test("不通过没写理由（少于 5 个字）不提交", async () => {
  stub.myTasks = () => Promise.resolve(MINE([SPOT]));
  stub.kbSamples = () => Promise.resolve({ items: ITEMS });
  const sent = [];
  stub.kbSample = (id) => { sent.push(id); return Promise.resolve({}); };
  const [, dlg] = await openSpot();
  const row = dlg.querySelector("tbody tr");
  await act(async () => { setVal(row.querySelector("select"), "fail"); });
  await act(async () => { setVal(row.querySelector("input"), "不对"); });
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent === "提交").click(); });
  await tick();
  expect(sent).toEqual([]);
  expect(dlg.textContent).toContain("不通过须写理由");
});

test("部分提交失败（走查 C5 乐观更新）：卡先移到“已处理 · 等重算”，失败退回待处理并提示原因", async () => {
  stub.myTasks = () => Promise.resolve(MINE([SPOT]));
  stub.kbSamples = () => Promise.resolve({ items: ITEMS });
  stub.kbSample = (id) => (id === 12 ? Promise.reject(new Error("不能抽检自己采纳的版本")) : Promise.resolve({}));
  const [c, dlg] = await openSpot();
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent === "提交").click(); });
  await tick();
  expect(c.querySelector('[aria-label="已处理 · 等重算"]')).toBeNull();
  expect(c.querySelector('button.tk[title="去抽检"]')).not.toBeNull();
  const alert = c.querySelector('[aria-label="提交提示"]');
  expect(alert.textContent).toContain("已退回待处理");
  expect(alert.textContent).toContain("不能抽检自己采纳的版本");
});
