// 六期 A180（55-v3 首页 C 页签）：我的任务升级为首页——一行问候、三层计数 + 本周完成环、三个快捷入口、
// 今天 / 本周分组（可以等收起）、右侧窄栏只放下次会议（临近呼吸点）和按项目的待我确认；首页不放图表
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { isoDay } from "./view.js";
import { ADVISOR_OPEN } from "../cockpitDrawer.js";

const stub = {};
const who = { roles: ["consultant"] };
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", displayName: "林舟", roles: who.roles } }),
}));
const { default: MyTasks } = await import("../pages/MyTasks.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/my-tasks"]}><Routes>
      <Route path="/my-tasks" element={<MyTasks />} />
    </Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; who.roles = ["consultant"]; globalThis.localStorage?.clear?.(); });

const card = (ref_id, layer, group, project_code, title) => ({ kind: "fact", ref_id, title, link: "/project/BANK-A", project_code,
  impact: 1, uncertainty: 0, score: 1, blocked: false, folded: false, returnable: false, fields: [], situation: "", supplement: "",
  action: "去处理", impact_text: "", minutes: 5, layer, group, domain: "project", priority: 1, know_type: "", card: [] });
const TASKS = [card(1, "today", "sign", "BANK-A", "事实清单待确认"), card(2, "today", "exception", "BANK-A", "资料回流逾期"),
  card(3, "week", "sign", "MFG-C", "接口人名单"), card(4, "week", "sign", "BANK-A", "汇报版本"), card(5, "wait", "material", "GRID-B", "补访谈纪要")];
const MINE = { tasks: TASKS, kinds: {}, quota: 10, folded: 0, pending: 5, minutes: 25, auto_done: 0, member_projects: 3, week: null };
const today = isoDay(new Date());
const MEET = { from: today, to: today, items: [
  { project_code: "BANK-A", name: "中期汇报预备会", stage: "分析", date: today, status: "current", slip_days: 0, strict: false, link: "/project/BANK-A/pm" },
  { project_code: "GRID-B", name: "第 6 场访谈", stage: "调研", date: "2000-01-01", status: "done", slip_days: 0, strict: true, link: "/project/GRID-B/x" },
] };

test("一行问候带名字与日期；今天 / 本周 / 可以等计数与本周完成环", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  expect(c.querySelector("h1").textContent).toMatch(/(早上好|下午好|晚上好|夜深了)，林舟/);
  const tiers = c.querySelector('[aria-label="待办计数"]');
  expect([...tiers.querySelectorAll("[data-tier]")].map((x) => `${x.dataset.tier}:${x.querySelector(".n").textContent}`))
    .toEqual(["today:2", "week:2", "wait:1"]);
  const ring = c.querySelector('[aria-label="本周完成"]');
  expect(ring.textContent).toContain("0/5");
  expect(ring.querySelector("svg circle")).not.toBeNull();
});

test("快捷入口：项目负责人有新建项目，顾问没有；问顾问助手与投料都在", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  let c = await render();
  let qa = c.querySelector('[aria-label="快捷入口"]');
  expect(qa.textContent).not.toContain("新建项目");
  expect(qa.textContent).toContain("问顾问助手");
  expect(qa.querySelector('a[href="/kb/intake"]').textContent).toContain("投料");
  act(() => root.unmount()); el.remove();
  who.roles = ["project_lead"];
  c = await render();
  qa = c.querySelector('[aria-label="快捷入口"]');
  expect(qa.querySelector('a[href="/projects?new=1"]').textContent).toContain("新建项目");
});

test("问顾问助手打开右侧顾问抽屉", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  const f = vi.fn();
  window.addEventListener(ADVISOR_OPEN, f);
  const btn = [...c.querySelectorAll('[aria-label="快捷入口"] button')].find((b) => b.textContent.includes("问顾问助手"));
  act(() => btn.click());
  window.removeEventListener(ADVISOR_OPEN, f);
  expect(f).toHaveBeenCalled();
});

test("可以等默认收起，点展开才列出", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  const wait = c.querySelector('[data-layer="wait"]');
  expect(wait.textContent).toContain("可以等 1 件已收起（含 1 件补资料），每日 08:30 汇总提醒");
  expect(wait.textContent).not.toContain("补访谈纪要");
  const btn = [...wait.querySelectorAll("button")].find((b) => b.textContent === "展开");
  act(() => btn.click());
  expect(c.querySelector('[data-layer="wait"]').textContent).toContain("补访谈纪要");
});

test("右侧窄栏：按项目的待我确认（件数、进项目）；下次会议只列今天及以后，今天的有呼吸点", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.myMeetings = () => Promise.resolve(MEET);
  const c = await render();
  const cf = c.querySelector('[aria-label="待我确认"]');
  const rows = [...cf.querySelectorAll("li")];
  expect(rows.map((r) => r.querySelector(".mono").textContent)).toEqual(["BANK-A", "MFG-C"]);
  expect(rows[0].textContent).toContain("2");
  expect(rows[0].querySelector("a").getAttribute("href")).toBe("/project/BANK-A");
  const m = c.querySelector('[aria-label="下次会议"]');
  expect(m.querySelectorAll("li").length).toBe(1);
  expect(m.querySelector(".breath")).not.toBeNull();
  expect(c.querySelector("canvas")).toBeNull();
});

test("57-v3：概况并入问候、无页首 cap 行；快捷入口是带图标的按钮，问顾问助手带“/”提示", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  expect(c.textContent).not.toContain("我的任务 · ");
  expect(c.querySelector('.greet [aria-label="任务概况"]').textContent).toBe("待处理 5 项 · 预计 25 分钟 · 每日额度 10 项");
  const qa = c.querySelector('[aria-label="快捷入口"]');
  expect([...qa.children].every((x) => x.classList.contains("u-btn") && x.querySelector("svg"))).toBe(true);
  expect(qa.querySelector("button .kbd").textContent).toBe("/");
  expect(qa.querySelector(".btn")).toBeNull();
});

test("57-v3：一个“待办”面板，表头一条分段筛选（u-seg），注明其余进每日汇总", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  const hd = c.querySelector('section.pnl[aria-label="待办"] > .hd');
  expect(hd.querySelector("h2").textContent).toBe("待办");
  expect([...hd.querySelectorAll(".u-seg")].map((x) => x.getAttribute("aria-label"))).toEqual(["项目 / 知识", "按类型筛选"]);
  expect(hd.textContent).toContain("其余进每日汇总（08:30）");
  expect(hd.querySelector('[aria-label="按类型筛选"] button svg')).not.toBeNull();
});

test("57-v3：按“/”打开顾问助手，输入框里打“/”不拦", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  const f = vi.fn();
  window.addEventListener(ADVISOR_OPEN, f);
  const inp = c.appendChild(document.createElement("input"));
  act(() => { inp.dispatchEvent(new KeyboardEvent("keydown", { key: "/", bubbles: true })); });
  expect(f).not.toHaveBeenCalled();
  act(() => { window.dispatchEvent(new KeyboardEvent("keydown", { key: "/" })); });
  window.removeEventListener(ADVISOR_OPEN, f);
  expect(f).toHaveBeenCalledTimes(1);
});
