// 走查 C5（总成 v3.5 第四节“完成”行）：知识卡乐观更新——点“通过”后卡立即移到“已处理 · 等重算”，失败回滚并提示；
// 服务端单格重算排队中的列在同一分组，重算完关卡并提示，格子没变好的以 kb_recheck 卡退回。接口一律打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { finished, finishedText, hidePending, recheckRows, settle } from "./recheck.js";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "ex", roles: ["knowledge_expert"] } }),
}));
const pushed = [];
vi.mock("../push.js", async (orig) => ({ ...(await orig()), onChange: (tables, fn) => { pushed.push([tables, fn]); return () => {}; } }));
const { default: MyTasks } = await import("../pages/MyTasks.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/my-tasks"]}><Routes><Route path="/my-tasks" element={<MyTasks />} /></Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { if (root) { act(() => root.unmount()); el.remove(); root = null; } for (const k in stub) delete stub[k]; });

const card = (kind, ref_id, title, extra = {}) => ({ kind, ref_id, refs: [ref_id], title, link: "", project_code: "", impact: 1,
  uncertainty: 0, score: 1, blocked: "", folded: false, returnable: false, fields: [], situation: "", supplement: "",
  action: "去抽检", impact_text: "", minutes: 5, layer: "week", group: "approve", domain: "knowledge", priority: 1,
  know_type: "认可", card: [], count: 1, batch: "", ...extra });
const SPOT = card("sample", 21, "条目 KB-T-21 待抽检");
const MINE = (tasks, rechecking = []) => ({ tasks, rechecking, kinds: {}, quota: 10, pending: tasks.length, minutes: 5,
  auto_done: 0, member_projects: 0, week: null });
const section = (c) => c.querySelector('[aria-label="已处理 · 等重算"]');
const submit = async (c) => {
  await act(async () => { c.querySelector('button.tk[title="去抽检"]').click(); });
  await tick();
  const dlg = c.querySelector('dialog[aria-label="抽检"]');
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent === "提交").click(); });
};

test("纯函数：隐藏乐观项、刷新后收掉已确认的、分组合并服务端排队、离开排队的分关卡与退回", () => {
  const pend = [{ key: "sample:21", title: "甲", ok: true }, { key: "practice:5", title: "乙", ok: false }];
  expect(hidePending([SPOT, card("practice", 6, "丙")], pend).map((t) => t.ref_id)).toEqual([6]);
  expect(settle(pend, []).map((p) => p.key)).toEqual(["practice:5"]);            // 已成功且清单里没了 → 收
  expect(settle(pend, [SPOT]).map((p) => p.key)).toEqual(["sample:21", "practice:5"]);
  expect(recheckRows(pend, [{ job: 9, doc_id: "KB-T-9" }]).map((r) => r.key)).toEqual(["sample:21", "practice:5", "job:9"]);
  const f = finished([{ job: 1 }, { job: 2 }, { job: 3 }], [{ job: 3 }], [card("kb_recheck", 2, "退回")]);
  expect(f).toEqual({ closed: 1, returned: 1 });
  expect(finishedText(f)).toBe("格子重算完成：1 张变好已关卡，1 张没变好已退回待处理");
  expect(finishedText({ closed: 0, returned: 0 })).toBe("");
});

test("乐观移动：点“通过”提交后卡立即移到“已处理 · 等重算”，接口返回后按服务端实况收卡", async () => {
  let tasks = [SPOT];
  stub.myTasks = () => Promise.resolve(MINE(tasks));
  stub.kbSamples = () => Promise.resolve({ items: [{ id: 21, doc_id: "KB-T-21", title: "条目甲" }] });
  let resolve;
  stub.kbSample = () => new Promise((r) => { resolve = r; });
  const c = await render();
  await submit(c);
  await tick();
  expect(section(c).textContent).toContain("条目 KB-T-21 待抽检");          // 接口还没返回，卡已移走
  expect(c.querySelector('button.tk[title="去抽检"]')).toBeNull();
  tasks = [];
  await act(async () => { resolve({}); });
  await tick();
  await tick();
  expect(section(c)).toBeNull();
});

test("失败回滚：接口报错，卡回到待处理原处并提示原因", async () => {
  stub.myTasks = () => Promise.resolve(MINE([SPOT]));
  stub.kbSamples = () => Promise.resolve({ items: [{ id: 21, doc_id: "KB-T-21", title: "条目甲" }] });
  let reject;
  stub.kbSample = () => new Promise((_, r) => { reject = r; });
  const c = await render();
  await submit(c);
  await tick();
  expect(section(c)).not.toBeNull();
  await act(async () => { reject(new Error("版本已不在抽检中")); });
  await tick();
  expect(section(c)).toBeNull();
  expect(c.querySelector('button.tk[title="去抽检"]')).not.toBeNull();
  expect(c.querySelector('[aria-label="提交提示"]').textContent).toContain("版本已不在抽检中");
});

test("服务端单格重算排队中列在“已处理 · 等重算”；重算完没变好的退回并提示", async () => {
  let r = MINE([], [{ job: 31, doc_id: "KB-T-31" }]);
  stub.myTasks = () => Promise.resolve(r);
  const c = await render();
  expect(section(c).textContent).toContain("KB-T-31 已认可");
  r = MINE([card("kb_recheck", 31, "KB-T-31 认可后格子没变好", { group: "exception", action: "去挂载", link: "/kb/card/low",
    situation: "认可后只重算了受影响检查点的格子，仍找不到" })]);
  const [tables, fn] = pushed.at(-1);                                         // 排队中才订阅推送（不轮询）
  expect(tables).toEqual(["jobs"]);
  await act(async () => { fn(); });                                           // 推送：重算任务结束
  await tick();
  expect(section(c)).toBeNull();
  expect(c.querySelector('[aria-label="提交提示"]').textContent).toContain("1 张没变好已退回待处理");
  expect(c.textContent).toContain("KB-T-31 认可后格子没变好");
});
