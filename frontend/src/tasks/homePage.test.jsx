// 六期 A180（55-v3 首页 C 页签）→ issue 1999（60-v10 data-page="tasks"）：一行问候 + 今天 / 本周 / 逾期计数（后端全量）；
// 快捷入口、待处理概况、预计分钟、每日额度删掉；今天 / 本周分组（以后再说收起、点开再取）；整卡点进处理页，退回在处理页里；
// 右栏 本周进度（后端真数）→ 下次会议 → 待我确认；首屏 brief 分页 30 条
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { bjToday } from "../localDate.js";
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
const { default: FromBack } = await import("../components/FromBack.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/my-tasks"]}><Routes>
      <Route path="/my-tasks" element={<MyTasks />} />
      <Route path="*" element={<><FromBack /><div data-testid="page">处理页</div></>} />
    </Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; who.roles = ["consultant"]; globalThis.localStorage?.clear?.(); globalThis.sessionStorage?.clear?.(); });

const card = (ref_id, layer, group, project_code, title) => ({ kind: "fact", ref_id, title, link: "/project/BANK-A", project_code,
  impact: 1, uncertainty: 0, score: 1, blocked: false, folded: false, returnable: false, fields: [], situation: "", supplement: "",
  action: "去处理", impact_text: "", minutes: 5, layer, group, domain: "project", priority: 1, know_type: "", card: [] });
const TASKS = [card(1, "today", "sign", "BANK-A", "事实清单待确认"), card(2, "today", "exception", "BANK-A", "资料回流逾期"),
  card(3, "week", "sign", "MFG-C", "接口人名单"), card(4, "week", "sign", "BANK-A", "汇报版本"), card(5, "wait", "material", "GRID-B", "补访谈纪要")];
const MINE = { tasks: TASKS, kinds: {}, quota: 10, folded: 0, pending: 5, minutes: 25, auto_done: 0, member_projects: 3, week: null };
const today = bjToday();   // issue 2311：“今天”按服务器北京时间
const MEET = { from: today, to: today, items: [
  { project_code: "BANK-A", name: "中期汇报预备会", stage: "分析", date: today, status: "current", slip_days: 0, strict: false, link: "/project/BANK-A/pm" },
  { project_code: "GRID-B", name: "第 6 场访谈", stage: "调研", date: "2000-01-01", status: "done", slip_days: 0, strict: true, link: "/project/GRID-B/x" },
] };

test("一行问候带名字与日期；今天 / 本周 / 逾期计数取后端全量计数", async () => {
  stub.myTasks = () => Promise.resolve({ ...MINE, counts: { today: 12, week: 8, later: 30, overdue: 3, done_this_week: 14 }, total: 53 });
  const c = await render();
  expect(c.querySelector("h1").textContent).toMatch(/(早上好|下午好|晚上好|夜深了)，林舟/);
  const tiers = c.querySelector('[aria-label="待办计数"]');
  expect([...tiers.querySelectorAll("[data-tier]")].map((x) => `${x.dataset.tier}:${x.querySelector(".n").textContent}`))
    .toEqual(["today:12", "week:8", "overdue:3"]);
});

test("删除项不出现：快捷入口（新建项目 / 问顾问助手 / 投料）、待处理概况、预计分钟、每日额度；问候栏不再有小环", async () => {
  who.roles = ["project_lead"];
  stub.myTasks = () => Promise.resolve({ ...MINE, tasks: TASKS.map((t) => ({ ...t, folded: t.ref_id === 5 })), member_projects: 0 });
  const c = await render();
  expect(c.querySelector('[aria-label="快捷入口"]')).toBeNull();
  for (const w of ["新建项目", "问顾问助手", "投料", "待处理", "预计", "分钟", "每日额度"]) expect(c.textContent).not.toContain(w);
  expect(c.querySelector('a[href="/projects?new=1"]')).toBeNull();
  expect(c.querySelector('.greet [aria-label="本周完成"]')).toBeNull();
  expect(c.querySelector(".greet svg")).toBeNull();
  expect(c.querySelectorAll('[aria-label="任务卡"] .u-btn')).toHaveLength(0);   // 列表上没有“去处理 / 退回”
});

test("排版对齐 60-v10：问候与筛选行在栅格内跨整行，待办面板不再带表头；右栏顺序 本周进度 → 下次会议 → 待我确认", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.myMeetings = () => Promise.resolve(MEET);
  const c = await render();
  const grid = c.querySelector(".home-grid");
  expect([...grid.children].slice(0, 2).map((x) => x.className)).toEqual(["greet", "qa"]);
  const qa = grid.querySelector(":scope > .qa");
  expect([...qa.querySelectorAll(".u-seg")].map((x) => x.getAttribute("aria-label"))).toEqual(["按类型筛选", "按项目筛选"]);
  expect(qa.querySelector('[aria-label="按类型筛选"] button svg')).not.toBeNull();
  expect(qa.textContent).toContain("3 个工作日提醒，7 天升级");   // #2451 ① 选 C：v10 文案与每日汇总两句都放
  expect(qa.textContent).toContain("其余进每日汇总（08:30）");
  expect(c.querySelector('section.pnl[aria-label="待办"] > .hd')).toBeNull();
  const rail = grid.querySelector(":scope > .rail5");
  expect([...rail.querySelectorAll(":scope > aside")].map((x) => x.getAttribute("aria-label"))).toEqual(["本周进度", "下次会议", "待我确认"]);
});

test("本周进度取后端真数（已完成 / 待办）；后端未给已完成数时只写待办，不在本地猜", async () => {
  stub.myTasks = () => Promise.resolve({ ...MINE, counts: { today: 2, week: 2, later: 1, overdue: 0, done_this_week: 14 } });
  let c = await render();
  let wk = c.querySelector('[aria-label="本周进度"]');
  expect(wk.querySelector("svg text").textContent).toBe("14/19");
  expect(wk.textContent).toContain("已完成 14 项");
  expect(wk.textContent).toContain("待办 5 项");
  act(() => root.unmount()); el.remove();
  stub.myTasks = () => Promise.resolve(MINE);
  c = await render();
  wk = c.querySelector('[aria-label="本周进度"]');
  expect(wk.textContent).not.toContain("已完成");
  expect(wk.textContent).toContain("待办 5 项");
});

test("以后再说默认收起，点展开才列出", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  const wait = c.querySelector('[data-layer="wait"]');
  expect(wait.textContent).toContain("以后再说 1 件已收起（含 1 件补资料），每日 08:30 汇总提醒");
  expect(wait.textContent).not.toContain("补访谈纪要");
  const btn = [...wait.querySelectorAll("button")].find((b) => b.textContent === "展开");
  act(() => btn.click());
  expect(c.querySelector('[data-layer="wait"]').textContent).toContain("补访谈纪要");
});

test("分页：首屏 brief 取 30 条；“以后再说”点开再取剩下的，追加到列表", async () => {
  const calls = [];
  const first = TASKS.slice(0, 4);
  stub.myTasks = (o) => {
    calls.push(o);
    return Promise.resolve(o?.offset ? { ...MINE, tasks: TASKS.slice(4), total: 5 }
      : { ...MINE, tasks: first, total: 5, counts: { today: 2, week: 2, later: 1, overdue: 0 } });
  };
  const c = await render();
  expect(calls[0]).toEqual({ limit: 30 });
  expect(c.querySelectorAll('[aria-label="任务卡"]')).toHaveLength(4);
  const wait = c.querySelector('[data-layer="wait"]');
  expect(wait.textContent).toContain("以后再说 1 件已收起");
  await act(async () => { [...wait.querySelectorAll("button")].find((b) => b.textContent === "展开").click(); });
  await tick();
  expect(calls[1]).toEqual({ offset: 4, limit: 500 });
  expect(c.querySelectorAll('[aria-label="任务卡"]')).toHaveLength(5);
  expect(c.querySelector('[data-layer="wait"]').textContent).toContain("补访谈纪要");
});

test("分页：没有以后再说时，剩下的用“加载更多”取", async () => {
  const calls = [];
  stub.myTasks = (o) => {
    calls.push(o);
    return Promise.resolve(o?.offset ? { ...MINE, tasks: TASKS.slice(2, 4), total: 4 } : { ...MINE, tasks: TASKS.slice(0, 2), total: 4 });
  };
  const c = await render();
  const btn = [...c.querySelectorAll("button")].find((b) => b.textContent.startsWith("加载更多"));
  expect(btn.textContent).toBe("加载更多（还有 2 项）");
  await act(async () => { btn.click(); });
  await tick();
  expect(calls[1]).toEqual({ offset: 2, limit: 500 });
  expect(c.querySelectorAll('[aria-label="任务卡"]')).toHaveLength(4);
  expect([...c.querySelectorAll("button")].some((b) => b.textContent.startsWith("加载更多"))).toBe(false);
});

test("整卡点击进处理页；退回在处理页里做（交 Agent 重写），退回后回我的任务", async () => {
  stub.myTasks = () => Promise.resolve({ ...MINE, tasks: [{ ...TASKS[0], kind: "confirmation", returnable: true, link: "/project/BANK-A/x" }] });
  const sent = [];
  stub.returnTask = (...a) => { sent.push(a); return Promise.resolve({}); };
  const c = await render();
  const tk = c.querySelector('[aria-label="任务卡"] a.tk');
  expect(tk.getAttribute("href")).toBe("/project/BANK-A/x");
  expect(tk.querySelector(".tt").textContent).toContain("事实清单待确认");
  await act(async () => { tk.dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0, cancelable: true })); });
  await tick();
  expect(c.querySelector('[data-testid="page"]')).not.toBeNull();
  const bar = c.querySelector('[aria-label="来源回跳"]');
  act(() => [...bar.querySelectorAll("button")].find((b) => b.textContent === "退回").click());
  const confirm = () => [...bar.querySelectorAll("button")].find((b) => b.textContent === "确认退回");
  expect(confirm().disabled).toBe(true);
  const inp = bar.querySelector('[aria-label="退回意见"]');
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(inp, "依据引错");
    inp.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await act(async () => { confirm().click(); });
  await tick();
  expect(sent).toEqual([["confirmation", 1, "依据引错"]]);
  expect(c.querySelector('[data-testid="page"]')).toBeNull();
  expect(c.textContent).toContain("已退回，交 Agent 重写");
});

test("不可退回的卡进处理页不出退回；签署不可代理的卡不可点", async () => {
  stub.myTasks = () => Promise.resolve({ ...MINE, tasks: [TASKS[0], { ...TASKS[1], kind: "deliverable_review", proxy_for: "linzhou" }] });
  const c = await render();
  const rows = [...c.querySelectorAll('[aria-label="任务卡"]')];
  expect(rows[1].querySelector("a.tk, button.tk")).toBeNull();
  await act(async () => { rows[0].querySelector("a.tk").dispatchEvent(new MouseEvent("click", { bubbles: true, button: 0, cancelable: true })); });
  await tick();
  const bar = c.querySelector('[aria-label="来源回跳"]');
  expect(bar).not.toBeNull();
  expect(bar.textContent).not.toContain("退回");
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
