// 六期 B49④ 萃取访谈：只进“我的任务”，就地打开抽屉看提纲、贴转写稿；受访人确认后才拆条目，可退回；显示贡献条目数。虚拟数据。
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
  useAuth: () => ({ status: "ok", user: { username: "vet", roles: ["consultant"] } }),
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
const type = (input, value) => {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
};

const TASK = (action) => ({ kind: "interview", ref_id: 7, title: "萃取访谈（SOC）：slot:SOC:practice.x", link: "/my-tasks?interview=7",
  project_code: "", impact: 2, uncertainty: 0, score: 2, blocked: "", folded: false, returnable: false, fields: [],
  situation: "预约 2026-12-10", supplement: "", action, impact_text: "", minutes: 15, layer: "week", group: "material",
  domain: "knowledge", priority: 4, know_type: "补经验", card: [] });
const MINE = (tasks) => ({ tasks, kinds: { interview: { name: "萃取访谈", count: tasks.length } }, quota: 10,
  pending: tasks.length, minutes: 15, auto_done: 0, member_projects: 1, week: null });
const IV = (status, role) => ({ id: 7, product: "SOC", topic: "slot:SOC:practice.x", status, role, interviewee: "vet",
  expert: "kexp", outline: "1. 公司通常怎么做？", outline_by: "agent", scheduled_on: "2026-12-10",
  transcript: status === "transcribed" ? "先做资产梳理" : "", contributed: { items: 2, interviews: 1, answers: 1 } });

test("专家：点卡打开抽屉看提纲，贴转写稿上传后重算收卡", async () => {
  let tasks = [TASK("上传转写稿")];
  stub.myTasks = () => Promise.resolve(MINE(tasks));
  stub.interview = () => Promise.resolve({ ...IV("scheduled", "expert") });
  const sent = [];
  stub.interviewTranscript = (id, text) => { sent.push([id, text]); tasks = []; return Promise.resolve({}); };
  const c = await render();
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "上传转写稿").click(); });
  await tick();
  const dlg = c.querySelector('dialog[aria-label="萃取访谈"]');
  expect(dlg.textContent).toContain("公司通常怎么做");
  expect(dlg.textContent).toContain("Agent 已备");
  expect(dlg.querySelector('[aria-label="我的贡献"]').textContent).toContain("2");
  const up = [...dlg.querySelectorAll("button")].find((b) => b.textContent === "上传转写稿");
  expect(up.disabled).toBe(true);
  await act(async () => { type(dlg.querySelector("textarea"), "先做资产梳理，再定级"); });
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent === "上传转写稿").click(); });
  await tick();
  expect(sent).toEqual([[7, "先做资产梳理，再定级"]]);
  expect(c.querySelector('dialog[aria-label="萃取访谈"]')).toBeNull();
  expect(c.textContent).not.toContain("slot:SOC:practice.x");
});

test("受访人：从链接直接打开，确认转写稿或退回", async () => {
  stub.myTasks = () => Promise.resolve(MINE([TASK("确认转写稿")]));
  stub.interview = () => Promise.resolve(IV("transcribed", "interviewee"));
  const calls = [];
  stub.extractionInterviewConfirm = (id) => { calls.push(["confirm", id]); return Promise.resolve({}); };
  stub.interviewReturn = (id) => { calls.push(["return", id]); return Promise.resolve({}); };
  const c = await render("/my-tasks?interview=7");
  const dlg = c.querySelector('dialog[aria-label="萃取访谈"]');
  expect(dlg.textContent).toContain("先做资产梳理");
  expect(dlg.querySelector("textarea")).toBeNull();
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent.startsWith("确认")).click(); });
  await tick();
  expect(calls).toEqual([["confirm", 7]]);
});
